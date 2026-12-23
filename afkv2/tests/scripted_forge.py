"""One scripted forge behind a gh and a glab that keep state: changes, pipelines, jobs and comments.

`install_scripted_forge` puts both tools on PATH and answers the handle that a test reads and steers.
Each tool call runs this file: `scripted_forge.py <folder> <gh or glab> <arguments>`. A command that it does not know
fails, and never reaches a real forge. Both tools show the same state, each in the answer shape of its own forge.
On Windows, cmd.exe reads the arguments first: send a text that holds a double quote on stdin. In one cmd.exe command
line, no command after a tool call runs. Git Bash has neither limit.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

TOOLS = ("gh", "glab")
LINE = "SCRIPTED_FORGE_LINE"
LOCK_SECONDS = 60
FINAL = ("success", "failed", "canceled")
STATUSES = ("manual", "running", *FINAL)
GITLAB, GITHUB = "https://gitlab.test", "https://github.test"
VALUE_FLAGS = {"-X", "--method", "-H", "--header", "-f", "--raw-field", "-F", "--field", "--output", "-R", "--repo", "--json",
               "--input", "--per-page", "--limit", "--source-branch", "--head", "--state", "--body-file", "--color",
               "--branch"}
SWITCHES = {("glab", "api"): {"--paginate"}, ("gh", "api"): {"--paginate"}, ("mr", "view"): {"--comments"}, ("mr", "list"): {"--all"},
            ("mr", "update"): {"--ready", "--draft", "--yes", "-y"}, ("pr", "ready"): {"--undo"}}
LONG = {"-X": "--method", "-H": "--header", "-f": "--raw-field", "-F": "--field", "-R": "--repo"}


# ---------------------------------------------------------------- the state on disk


def _hold(file):
    """Lock the open file until it closes. The system frees the lock of a process that was killed."""
    deadline = time.monotonic() + LOCK_SECONDS
    while True:
        try:
            if os.name == "nt":
                import msvcrt
                file.seek(0)
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except OSError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.02)


class Store:
    """The state and the call record of one scripted forge, shared by the tool processes and the test."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.state_file, self.record_file = self.folder / "state.json", self.folder / "calls.jsonl"

    @contextlib.contextmanager
    def edit(self):
        """The state, locked; it is saved when the block ends with no error."""
        with open(self.folder / "lock", "a+b") as lock:
            _hold(lock)
            state = json.loads(self.state_file.read_text(encoding="utf-8"))
            yield state
            temporary = self.state_file.with_suffix(".tmp")
            temporary.write_text(json.dumps(state, indent=1), encoding="utf-8")
            os.replace(temporary, self.state_file)

    def record(self, call):
        with open(self.record_file, "a", encoding="utf-8") as record:
            record.write(json.dumps(call) + "\n")


def _git(state, *args):
    done = subprocess.run(["git", "-C", state["origin"], *args], capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
    return done.stdout.decode("utf-8", "replace") if done.returncode == 0 else ""


def _branches(state):
    return dict(line.split(" ") for line in _git(state, "for-each-ref", "--format=%(refname:lstrip=2) %(objectname)", "refs/heads").splitlines())


def _current_branch():
    done = subprocess.run(["git", "branch", "--show-current"], capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
    return done.stdout.decode("utf-8", "replace").strip()


def _new_id(state):
    state["last_id"] += 1
    return state["last_id"]


def _pipeline(state, branch):
    """The pipeline of the head commit of a branch in origin. A commit that has none gets one, as after a push."""
    sha = _branches(state).get(branch, "")
    if sha and sha not in state["pipelines"]:
        jobs = [{"id": _new_id(state), "name": name, "status": "manual", "log": ""} for name in state["jobs"]]
        for job in jobs:
            if state["jobs"][job["name"]] == "automatic":
                _finish(state, sha, job)
        state["pipelines"][sha] = {"id": _new_id(state), "sha": sha, "jobs": jobs}
    return state["pipelines"].get(sha)


def _newest_runs(pipeline):
    return [job for job in pipeline["jobs"] if not job.get("retried")]


def _automatic_status(state, pipeline):
    """A manual job is optional: only its run counts for the pipeline, and its result does not."""
    seen = {job["status"] for job in _newest_runs(pipeline) if state["jobs"][job["name"]] == "automatic" or job["status"] == "running"}
    return next((word for word in ("running", "failed", "canceled") if word in seen), "success")


def _read_jobs(state, pipeline):
    """The jobs as one call shows them. A running job ends after `reads_of_a_run` calls that show it."""
    for job in pipeline["jobs"] if pipeline else []:
        if job["status"] == "running" and "reads_left" in job:
            if job["reads_left"]:
                job["reads_left"] -= 1
            else:
                del job["reads_left"]
                _finish(state, pipeline["sha"], job)
    return _newest_runs(pipeline) if pipeline else []


def _finish(state, sha, job):
    for rule in state["rules"]:
        if rule["job"] == job["name"] and rule["text"] in _git(state, "show", f"{sha}:{rule['path']}"):
            job["status"], job["log"] = "failed", f"checking the tree of {sha}\nERROR: {rule['message']}\n"
            return
    job["status"], job["log"] = "success", f"checking the tree of {sha}\nevery check passed\n"


# ---------------------------------------------------------------- one tool call


class Failed(Exception):
    """The tool prints this text on stderr and exits 1."""


class Call:
    """One command line of gh or glab: its words, its flags, and the writes that it made."""

    def __init__(self, tool, args):
        switches = []
        self.state, self.words, self.flags, self.writes, self.stdin = {}, [], {}, [], None
        rest = list(args)
        while rest:
            word = rest.pop(0)
            name, equals, value = word.partition("=") if word.startswith("--") else (word, "", "")
            if name in VALUE_FLAGS:
                self.flags.setdefault(LONG.get(name, name), []).append(value if equals else rest.pop(0) if rest else "")
            elif word.startswith("-"):
                switches.append(word)
            else:
                self.words.append(word)
        command = (tool, "api") if self.words[:1] == ["api"] else tuple(self.words[:2])
        unknown = set(switches) - SWITCHES.get(command, set())
        if unknown:
            raise Failed(f"the scripted forge does not know the flags {sorted(unknown)} of {tool} {' '.join(self.words)}")
        self.flags.update({word: [""] for word in switches})
        fields = self.flags.get("--field", [])
        if "-" in (self.flag("--input"), self.flag("--body-file")) or any(field.endswith("=@-") for field in fields):
            self.stdin = sys.stdin.buffer.read().decode("utf-8", "replace")

    def flag(self, name, default=""):
        return self.flags.get(name, [default])[-1]

    def fields(self):
        """The body of an API call: JSON on stdin, or the field flags."""
        if self.flag("--input") == "-":
            return json.loads(self.stdin)
        if self.flag("--input"):
            return json.loads(Path(self.flag("--input")).read_text(encoding="utf-8"))
        fields = dict(field.split("=", 1) for field in self.flags.get("--raw-field", []))
        for field in self.flags.get("--field", []):
            name, value = field.split("=", 1)
            if value.startswith("@"):
                value = self.stdin if value == "@-" else Path(value[1:]).read_text(encoding="utf-8")
            fields[name] = value
        return fields

    def method(self):
        return self.flag("--method") or ("POST" if self.flags.keys() & {"--raw-field", "--field", "--input"} else "GET")

    def write(self, kind, number, **more):
        self.writes.append({"write": kind, "change": number, **more})

    def change(self, reference):
        """The change of a number, a url or a source branch."""
        number = re.fullmatch(r"[!#]?(\d+)|https?://.+/(?:pull|merge_requests)/(\d+)/?", str(reference))
        if number and (number[1] or number[2]) in self.state["changes"]:
            return self.state["changes"][number[1] or number[2]]
        return self.of_branch(reference)

    def of_branch(self, branch):
        """The newest change of a source branch, an open one first."""
        found = [change for change in self.state["changes"].values() if change["source"] == branch]
        if not found:
            raise Failed(f"no change {branch}: 404 not found (HTTP 404)")
        return max(found, key=lambda change: (change["state"] == "opened", int(change["id"])))

    def named_change(self):
        """The change that the third word names; with no third word, the change of the current branch."""
        return self.change(self.words[2]) if len(self.words) > 2 else self.of_branch(_current_branch())

    def listed(self, branch, state):
        """The changes in one state, or in each state for `all`; of one source branch when it is given."""
        return [change for change in self.state["changes"].values()
                if branch in ("", change["source"]) and state in ("all", change["state"])]

    def set_draft(self, change, draft):
        if change["draft"] == draft or (draft and change["stays_ready"]):
            return
        change["draft"] = draft
        self.write("draft" if draft else "ready", change["id"])

    def set_body(self, change, body):
        change["body"] = body
        self.write("body", change["id"], body=body)

    def add_note(self, change, body):
        note = {"id": _new_id(self.state), "author": self.state["login"], "body": body,
                "created_at": f"2026-01-01T{len(change['notes']) // 60:02}:{len(change['notes']) % 60:02}:00Z"}
        change["notes"].append(note)
        self.write("comment", change["id"], body=body)
        return note


# ---------------------------------------------------------------- glab


def _mr_url(state, change):
    return f"{GITLAB}/{state['project']}/-/merge_requests/{change['id']}"


def _job_answer(state, job):
    return {"id": job["id"], "name": job["name"], "status": job["status"], "web_url": f"{GITLAB}/{state['project']}/-/jobs/{job['id']}"}


def _pipeline_answer(state, branch):
    pipeline = _pipeline(state, branch)
    if not pipeline:
        return None
    _read_jobs(state, pipeline)
    return {"id": pipeline["id"], "project_id": 1, "sha": pipeline["sha"], "ref": branch, "status": _automatic_status(state, pipeline),
            "web_url": f"{GITLAB}/{state['project']}/-/pipelines/{pipeline['id']}"}


def _merge_request(call, change):
    state, heads = call.state, _branches(call.state)
    head, base = heads.get(change["source"], ""), heads.get(change["target"], "")
    answer = {"iid": int(change["id"]), "state": change["state"], "draft": change["draft"], "sha": head,
              "title": ("Draft: " if change["draft"] else "") + change["title"], "description": change["body"],
              "web_url": _mr_url(state, change), "source_branch": change["source"], "target_branch": change["target"],
              "author": {"username": change["author"]}, "source_project_id": 2 if change["fork"] else 1, "target_project_id": 1,
              "diff_refs": {"base_sha": base, "start_sha": base, "head_sha": head}, "head_pipeline": _pipeline_answer(state, change["source"])}
    if "--comments" in call.flags:
        answer["Notes"] = [_gitlab_note(state, change, note) for note in change["notes"]]
    return answer


def _gitlab_note(state, change, note):
    return {"id": note["id"], "author": {"username": note["author"]}, "body": note["body"], "system": False, "type": None,
            "created_at": note["created_at"], "updated_at": note["created_at"], "web_url": f"{_mr_url(state, change)}#note_{note['id']}"}


def _find_job(state, ident):
    for pipeline in state["pipelines"].values():
        for job in pipeline["jobs"]:
            if str(job["id"]) == ident:
                return pipeline, job
    raise Failed("glab: 404 Not found (HTTP 404)")


def _run_job(state, pipeline, job):
    """Run a job that never ran, or run a finished one again as a new job."""
    if job["status"] in FINAL:
        job["retried"] = True
        job = {"id": _new_id(state), "name": job["name"]}
        pipeline["jobs"].append(job)
    job.update(status="running", log="", reads_left=state["reads_of_a_run"])
    return job


def _start_job(call, ident, action):
    state = call.state
    pipeline, job = _find_job(state, ident)
    if not state["may_start"]:
        raise Failed("glab: 403 Forbidden (HTTP 403)")
    if action == "play" and job["status"] != "manual":
        raise Failed("glab: 400 Bad request - Unplayable Job (HTTP 400)")
    if action == "retry" and (job["status"] not in FINAL or job.get("retried")):
        raise Failed("glab: 403 Forbidden - Job is not retryable (HTTP 403)")
    job = _run_job(state, pipeline, job)
    number = next((change["id"] for change in state["changes"].values() if _pipeline(state, change["source"]) is pipeline), "")
    call.write("start", number, job=job["name"], sha=pipeline["sha"])
    return _job_answer(state, job)


def _trace(state, ident):
    pipeline, job = _find_job(state, ident)
    _read_jobs(state, pipeline)
    return job["log"] or f"the job is {job['status']}\n"


def _glab_api(call):
    state, method = call.state, call.method()
    path = urllib.parse.urlsplit(call.words[1]).path.strip("/")
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(call.words[1]).query))
    if path == "graphql" and re.search(r"^\s*query\b.*\b(notes|comments|reviewThreads)\b", call.fields().get("query", ""), re.DOTALL):
        change = call.change(call.fields()["iid"])
        nodes = [{"id": f"gid://gitlab/Note/{note['id']}", "author": {"id": note["author"]}, "lastEditedBy": None} for note in change["notes"]]
        return {"data": {"project": {"mergeRequest": {"notes": {"nodes": nodes, "pageInfo": {"hasNextPage": False}}}}}}
    if path == "user":
        return {"id": 1, "username": state["login"]}
    project = re.fullmatch(r"projects/[^/]+(?:/(.+))?", path)
    rest = (project[1] or "") if project else None
    if rest == "" and method == "GET":
        return {"id": 1, "path_with_namespace": state["project"], "web_url": f"{GITLAB}/{state['project']}", "default_branch": "main"}
    if found := re.fullmatch(r"merge_requests/(\d+)", rest or ""):
        change = call.change(found[1])
        if method == "PUT" and set(fields := call.fields()) == {"description"}:
            call.set_body(change, fields["description"])
            return _merge_request(call, change)
        if method == "GET":
            return _merge_request(call, change)
    if found := re.fullmatch(r"merge_requests/(\d+)/notes", rest or ""):
        change = call.change(found[1])
        if method == "POST":
            return _gitlab_note(state, change, call.add_note(change, call.fields()["body"]))
        if method == "GET":
            return [_gitlab_note(state, change, note) for note in change["notes"]]
    if rest == "pipelines" and method == "GET" and "ref" in query:
        found = _pipeline_answer(state, query["ref"])
        return [found] if found else []
    if re.fullmatch(r"merge_requests/\d+/discussions", rest or "") and method == "GET":
        return []
    if found := re.fullmatch(r"pipelines/(\d+)/jobs", rest or ""):
        pipeline = next((item for item in state["pipelines"].values() if str(item["id"]) == found[1]), None)
        if pipeline:
            return [_job_answer(state, job) for job in _read_jobs(state, pipeline)]
    if (found := re.fullmatch(r"jobs/(\d+)/(play|retry)", rest or "")) and method == "POST":
        return _start_job(call, *found.groups())
    if (found := re.fullmatch(r"jobs/(\d+)(/trace)?", rest or "")) and method == "GET":
        log = _trace(state, found[1])
        return log if found[2] else _job_answer(state, _find_job(state, found[1])[1])
    raise Failed(f"the scripted forge has no {method} {path}")


def glab(call):
    words = call.words
    if words[:2] == ["auth", "status"]:
        return f"Logged in to gitlab.test as {call.state['login']}\n"
    if words[:1] == ["api"] and len(words) == 2:
        return _glab_api(call)
    if words[:2] == ["mr", "view"] and len(words) < 4:
        return _merge_request(call, call.named_change())
    if words == ["mr", "list"]:
        state = "all" if "--all" in call.flags else "opened"
        return [_merge_request(call, change) for change in call.listed(call.flag("--source-branch"), state)]
    if words == ["ci", "status"]:
        return _pipeline_answer(call.state, call.flag("--branch") or _current_branch())
    if words[:2] == ["mr", "update"] and len(words) < 4 and len(call.flags.keys() & {"--ready", "--draft"}) == 1:
        call.set_draft(call.named_change(), "--draft" in call.flags)
        return "updated\n"
    if words[:2] == ["mr", "diff"] and len(words) < 4:
        change = call.named_change()
        return _git(call.state, "diff", f"{change['target']}...{change['source']}")
    if words[:2] == ["ci", "trace"] and len(words) == 3:
        return _trace(call.state, words[2])
    raise Failed(f"the scripted forge has no glab {' '.join(words)}")


# ---------------------------------------------------------------- gh


def _checks(call, pipeline, jobs):
    """A job that nobody started leaves no check run."""
    checks = []
    for job in jobs:
        if job["status"] != "manual":
            done = job["status"] in FINAL
            word = {"success": "success", "failed": "failure", "canceled": "cancelled"}.get(job["status"])
            checks.append({"id": job["id"], "name": job["name"], "status": "completed" if done else "in_progress", "conclusion": word,
                           "html_url": f"{GITHUB}/{call.state['project']}/actions/runs/{pipeline['id']}/job/{job['id']}"})
    return checks


def _pull_request(call, change):
    state, heads, pipeline = call.state, _branches(call.state), _pipeline(call.state, change["source"])
    answer = {"number": int(change["id"]), "url": f"{GITHUB}/{state['project']}/pull/{change['id']}", "title": change["title"],
              "body": change["body"], "state": {"opened": "OPEN"}.get(change["state"], change["state"].upper()), "isDraft": change["draft"],
              "headRefName": change["source"], "baseRefName": change["target"], "headRefOid": heads.get(change["source"], ""),
              "baseRefOid": heads.get(change["target"], ""), "isCrossRepository": change["fork"],
              "headRepository": {"nameWithOwner": state["project"]}, "author": {"login": change["author"]},
              "statusCheckRollup": [{"name": check["name"], "status": check["status"].upper(), "conclusion": (check["conclusion"] or "").upper()}
                                    for check in _checks(call, pipeline, _read_jobs(state, pipeline))]}
    wanted = [name for name in call.flag("--json").split(",") if name]
    if not wanted or set(wanted) - set(answer):
        raise Failed(f"the scripted forge has no pull request fields {sorted(set(wanted) - set(answer))}: name them with --json")
    return {name: answer[name] for name in wanted}


def _github_note(state, change, note):
    return {"id": note["id"], "user": {"login": note["author"]}, "body": note["body"], "created_at": note["created_at"],
            "updated_at": note["created_at"], "html_url": f"{GITHUB}/{state['project']}/pull/{change['id']}#issuecomment-{note['id']}"}


def _gh_api(call):
    state, method, path = call.state, call.method(), urllib.parse.urlsplit(call.words[1]).path.strip("/")
    if path == "user":
        return {"login": state["login"]}
    if path == "graphql" and re.search(r"^\s*query\b.*\b(notes|comments|reviewThreads)\b", call.fields().get("query", ""), re.DOTALL):
        nodes = [{"databaseId": note["id"], "lastEditedAt": None} for note in call.change(call.fields()["number"])["notes"]]
        return {"data": {"repository": {"pullRequest": {
            "comments": {"nodes": nodes, "pageInfo": {"hasNextPage": False}},
            "reviewThreads": {"nodes": [], "pageInfo": {"hasNextPage": False}}}}}}
    if re.fullmatch(r"repos/[^/]+/[^/]+/pulls/\d+/comments", path) and method == "GET":
        return []
    if (found := re.fullmatch(r"repos/[^/]+/[^/]+/commits/(\w+)/check-runs", path)) and method == "GET":
        for branch in _branches(state):
            _pipeline(state, branch)
        pipeline = state["pipelines"].get(found[1])
        _read_jobs(state, pipeline)
        checks = _checks(call, pipeline, pipeline["jobs"] if pipeline else [])
        return {"total_count": len(checks), "check_runs": checks}
    if found := re.fullmatch(r"repos/[^/]+/[^/]+/issues/(\d+)/comments", path):
        change = call.change(found[1])
        if method == "POST":
            return _github_note(state, change, call.add_note(change, call.fields()["body"]))
        if method == "GET":
            return [_github_note(state, change, note) for note in change["notes"]]
    raise Failed(f"the scripted forge has no {method} {path}")


def gh(call):
    words = call.words
    if words[:2] == ["auth", "status"]:
        return f"Logged in to github.test account {call.state['login']}\n"
    if words[:1] == ["api"] and len(words) == 2:
        return _gh_api(call)
    if words[:2] == ["repo", "view"]:
        return {"nameWithOwner": call.state["project"]}
    if words[:2] == ["pr", "view"] and len(words) < 4:
        return _pull_request(call, call.named_change())
    if words == ["pr", "list"]:
        state = {"open": "opened"}.get(call.flag("--state", "open"), call.flag("--state"))
        return [_pull_request(call, change) for change in call.listed(call.flag("--head"), state)]
    if words[:2] == ["pr", "ready"] and len(words) < 4:
        call.set_draft(call.named_change(), "--undo" in call.flags)
        return ""
    if words[:2] == ["pr", "edit"] and len(words) < 4 and call.flag("--body-file") == "-":
        call.set_body(call.named_change(), call.stdin)
        return ""
    if words[:2] == ["pr", "diff"] and len(words) < 4:
        change = call.named_change()
        return _git(call.state, "diff", f"{change['target']}...{change['source']}")
    raise Failed(f"the scripted forge has no gh {' '.join(words)}")


# ---------------------------------------------------------------- the launchers


def _arguments(tool, args):
    """The arguments as the caller sent them. cmd.exe cuts a .cmd's arguments at `&` and at a line end, so on Windows
    they come from the command line of cmd.exe itself."""
    line = os.environ.pop(LINE, "")
    found = re.search(rf'/c\s+("*)[^"]*[\\/]{tool}\.cmd("?)', line, re.IGNORECASE)
    if os.name != "nt" or not found:
        return args
    rest = line[found.end():]
    if len(found[1]) > len(found[2]):
        rest = rest.rstrip().removesuffix('"')
    import ctypes
    split, count = ctypes.windll.shell32.CommandLineToArgvW, ctypes.c_int()
    split.argtypes, split.restype = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_int)], ctypes.POINTER(ctypes.c_wchar_p)
    return split(f"{tool} {rest}", ctypes.byref(count))[1:count.value]


def _write_launchers(folder):
    bin_folder = folder / "bin"
    bin_folder.mkdir()
    python, script, home = (Path(path).as_posix() for path in (sys.executable, Path(__file__).resolve(), folder))
    for tool in TOOLS:
        launcher = bin_folder / tool
        launcher.write_text(f'#!/bin/sh\nexec "{python}" "{script}" "{home}" {tool} "$@"\n', encoding="utf-8", newline="\n")
        launcher.chmod(0o755)
        if os.name == "nt":
            # `exit` with no /b ends cmd.exe, so it does not run the part after an `&` as a command.
            (bin_folder / f"{tool}.cmd").write_text(
                f'@echo off\nsetlocal EnableDelayedExpansion\nset "{LINE}=!cmdcmdline!"\nsetlocal DisableDelayedExpansion\n'
                f'"{python}" "{script}" "{home}" {tool} %*\nexit %errorlevel%\n',
                encoding="utf-8", newline="\r\n")
    return bin_folder


def main(folder, tool, *args):
    args = _arguments(tool, args)
    store, failure, out, call = Store(folder), None, "", None
    # The input is read before the state is locked: it can come from another call of this forge.
    try:
        call = Call(tool, args)
    except Failed as error:
        failure = str(error)
    with store.edit() as state:
        origin = _branches(state)
        if call:
            call.state = state
            try:
                out = {"gh": gh, "glab": glab}[tool](call)
            except Failed as error:
                failure = str(error)
            except Exception as error:
                failure = f"the scripted forge cannot answer this call: {type(error).__name__}: {error}"
        store.record({"tool": tool, "args": list(args), "stdin": call.stdin if call else None, "origin": origin,
                      "exit": 1 if failure else 0, "error": failure, "writes": call.writes if call else []})
    sys.stdout.buffer.write((out if isinstance(out, str) else json.dumps(out)).encode("utf-8"))
    if failure:
        sys.stderr.write(failure)
    return 1 if failure else 0


# ---------------------------------------------------------------- the handle of the test


class ScriptedForge:
    """Reads and steers the forge from a test, outside the record of the tool calls."""

    def __init__(self, folder):
        self.folder, self._store = Path(folder), Store(folder)

    def state(self):
        with self._store.edit() as state:
            return state

    def calls(self):
        """Each tool call in order: `tool`, `args`, `stdin`, `origin` (branch to commit at that time), `exit`, `error`, `writes`."""
        if not self._store.record_file.exists():
            return []
        return [json.loads(line) for line in self._store.record_file.read_text(encoding="utf-8").splitlines()]

    def writes(self, kind=None):
        """What the calls changed, in order: `comment`, `body`, `start`, `ready` or `draft`. A write with no effect is none."""
        return [write for call in self.calls() for write in call["writes"] if kind in (None, write["write"])]

    def change(self, number):
        return self.state()["changes"][str(number)]

    def add_change(self, number, *, source, target, author=None, draft=True, fork=False, stays_ready=False):
        """`stays_ready`: the forge accepts a Draft write and leaves the change Ready."""
        number = str(number)
        with self._store.edit() as state:
            missing = {source, target} - set(_branches(state))
            assert not missing, f"origin has no branch {missing}"
            state["changes"][number] = {"id": number, "source": source, "target": target, "author": author or state["login"], "draft": draft,
                                        "fork": fork, "stays_ready": stays_ready, "state": "opened", "title": f"Change {number}",
                                        "body": "", "notes": []}

    def edit_change(self, number, **fields):
        with self._store.edit() as state:
            change = state["changes"][str(number)]
            assert set(fields) <= set(change), f"a change has no {set(fields) - set(change)}"
            change.update(fields)

    def set_job(self, number, name, status):
        """Set the newest run of a job on the head commit to `manual`, `running`, `success`, `failed` or `canceled`.
        `running` stays until the next `set_job`. None takes the job out of the pipeline."""
        assert status is None or status in STATUSES, f"no job status {status}"
        with self._store.edit() as state:
            assert name in state["jobs"], f"no job {name}"
            pipeline = _pipeline(state, state["changes"][str(number)]["source"])
            old = [job for job in pipeline["jobs"] if job["name"] == name]
            if status is None:
                pipeline["jobs"] = [job for job in pipeline["jobs"] if job["name"] != name]
            elif old:
                old[-1].update(status=status, log=f"the job ended as {status}\n" if status in FINAL else "")
                old[-1].pop("reads_left", None)
            else:
                pipeline["jobs"].append({"id": _new_id(state), "name": name, "status": status, "log": ""})

    def start_job(self, number, name):
        """Start a job of the head commit as a person does in the forge."""
        with self._store.edit() as state:
            pipeline = _pipeline(state, state["changes"][str(number)]["source"])
            [job] = [job for job in _newest_runs(pipeline) if job["name"] == name]
            assert job["status"] != "running", f"{name} runs already"
            _run_job(state, pipeline, job)

    def add_rule(self, job, path, text, message):
        """Each later run of the job fails with `message` in its log while the file `path` of the commit holds `text`."""
        with self._store.edit() as state:
            assert job in state["jobs"], f"no job {job}"
            state["rules"].append({"job": job, "path": path, "text": text, "message": message})

    def may_start(self, allowed):
        with self._store.edit() as state:
            state["may_start"] = allowed


def serve_repository(environ, address, project="acme/widgets"):
    """Make git reach the repository `project` of both forges at `address`, for each process that runs with `environ`."""
    environ["GIT_CONFIG_COUNT"] = "2"
    for number, site in enumerate((GITLAB, GITHUB)):
        environ[f"GIT_CONFIG_KEY_{number}"] = f"url.{Path(address).as_posix()}.insteadOf"
        environ[f"GIT_CONFIG_VALUE_{number}"] = f"{site}/{project}.git"


def install_scripted_forge(folder, origin, environ, *, jobs=None, login="dev", project="acme/widgets", reads_of_a_run=2):
    """Make the forge of the bare repository `origin` in the new folder `folder`, put its gh and glab first on the PATH
    of `environ`, and answer its handle. `jobs`: job name to `automatic` (ends at once) or `manual` (optional)."""
    jobs = {"lint": "automatic", "full-build": "manual"} if jobs is None else jobs
    assert set(jobs.values()) <= {"automatic", "manual"}, f"no such job kind in {jobs}"
    folder, origin = Path(folder).resolve(), Path(origin).resolve()
    assert _branches({"origin": str(origin)}), f"{origin} is no git repository with a branch"
    folder.mkdir(parents=True)
    state = {"origin": str(origin), "login": login, "project": project, "last_id": 100, "may_start": True, "reads_of_a_run": reads_of_a_run,
             "jobs": jobs, "rules": [], "changes": {}, "pipelines": {}}
    (folder / "state.json").write_text(json.dumps(state), encoding="utf-8")
    environ["PATH"] = os.pathsep.join([str(_write_launchers(folder)), environ["PATH"]])
    serve_repository(environ, origin, project)
    return ScriptedForge(folder)


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
