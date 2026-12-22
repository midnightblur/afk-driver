"""One scripted forge behind a gh and a glab that keep state: changes, pipelines, jobs and comments.

`install_scripted_forge` puts both tools on PATH and answers the handle that a test reads and steers.
Each tool call runs this file: `scripted_forge.py <folder> <gh or glab> <arguments>`. A command that it does not know
fails, and never reaches a real forge. Both tools show the same state, each in the answer shape of its own forge.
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
GITLAB, GITHUB = "https://gitlab.test", "https://github.test"
VALUE_FLAGS = {"-X", "--method", "-H", "--header", "-f", "--raw-field", "-F", "--field", "--output", "-R", "--repo", "--json",
               "--input", "--per-page", "--limit", "--source-branch", "--head", "--state", "--body-file"}
SWITCHES = {"--ready", "--draft", "--undo", "--paginate", "--all"}
LONG = {"-X": "--method", "-H": "--header", "-f": "--raw-field", "-F": "--field", "-R": "--repo"}


# ---------------------------------------------------------------- the state on disk


class Store:
    """The state and the call record of one scripted forge, shared by the tool processes and the test."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.state_file, self.record_file = self.folder / "state.json", self.folder / "calls.jsonl"

    @contextlib.contextmanager
    def edit(self):
        """The state, locked; it is saved when the block ends with no error."""
        lock, deadline = self.folder / "lock", time.monotonic() + LOCK_SECONDS
        while True:
            try:
                lock.mkdir()
                break
            except (FileExistsError, PermissionError):
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.02)
        try:
            state = json.loads(self.state_file.read_text(encoding="utf-8"))
            yield state
            self.state_file.write_text(json.dumps(state, indent=1), encoding="utf-8")
        finally:
            lock.rmdir()

    def record(self, call):
        with open(self.record_file, "a", encoding="utf-8") as record:
            record.write(json.dumps(call) + "\n")


def _git(state, *args):
    done = subprocess.run(["git", "-C", state["origin"], *args], capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
    return done.stdout.decode("utf-8", "replace") if done.returncode == 0 else ""


def _branches(state):
    return dict(line.split(" ") for line in _git(state, "for-each-ref", "--format=%(refname:lstrip=2) %(objectname)", "refs/heads").splitlines())


def _new_id(state):
    state["last_id"] += 1
    return state["last_id"]


def _pipeline(state, change):
    """The pipeline of the change's head commit in origin. A commit that has none gets one, as after a push."""
    sha = _branches(state).get(change["source"], "")
    if sha and sha not in state["pipelines"]:
        jobs = [{"id": _new_id(state), "name": name, "status": "manual" if kind == "manual" else "success", "log": ""}
                for name, kind in state["jobs"].items()]
        state["pipelines"][sha] = {"id": _new_id(state), "sha": sha, "jobs": jobs}
    return state["pipelines"].get(sha)


def _automatic_status(state, pipeline):
    """A manual job is optional: its result does not count for the pipeline."""
    seen = {job["status"] for job in pipeline["jobs"] if state["jobs"].get(job["name"]) != "manual"}
    return next((word for word in ("running", "failed", "canceled") if word in seen), "success")


def _read_jobs(state, pipeline):
    """The jobs as one read of the list shows them. A running job ends after `reads_of_a_run` reads."""
    for job in pipeline["jobs"]:
        if job["status"] == "running" and "reads_left" in job:
            if job["reads_left"]:
                job["reads_left"] -= 1
            else:
                _finish(state, pipeline, job)
    return pipeline["jobs"]


def _finish(state, pipeline, job):
    del job["reads_left"]
    for rule in state["rules"]:
        if rule["job"] == job["name"] and rule["text"] in _git(state, "show", f"{pipeline['sha']}:{rule['path']}"):
            job["status"], job["log"] = "failed", f"checking the tree of {pipeline['sha']}\nERROR: {rule['message']}\n"
            return
    job["status"], job["log"] = "success", f"checking the tree of {pipeline['sha']}\nevery check passed\n"


# ---------------------------------------------------------------- one tool call


class Failed(Exception):
    """The tool prints this text on stderr and exits 1."""


class Call:
    """One command line of gh or glab: its words, its flags, and the writes that it made."""

    def __init__(self, state, args):
        self.state, self.words, self.flags, self.writes, self.stdin = state, [], {}, [], None
        rest = list(args)
        while rest:
            word = rest.pop(0)
            name, equals, value = word.partition("=") if word.startswith("--") else (word, "", "")
            if name in VALUE_FLAGS:
                self.flags.setdefault(LONG.get(name, name), []).append(value if equals else rest.pop(0) if rest else "")
            elif word in SWITCHES:
                self.flags[word] = [""]
            elif word.startswith("-"):
                raise Failed(f"the scripted forge does not know the flag {word}")
            else:
                self.words.append(word)

    def flag(self, name, default=""):
        return self.flags.get(name, [default])[-1]

    def read_stdin(self):
        if self.stdin is None:
            self.stdin = sys.stdin.buffer.read().decode("utf-8")
        return self.stdin

    def fields(self):
        """The body of an API call: JSON on stdin, or the field flags."""
        if self.flag("--input") == "-":
            return json.loads(self.read_stdin())
        return dict(field.split("=", 1) for field in self.flags.get("--raw-field", []) + self.flags.get("--field", []))

    def method(self):
        return self.flag("--method") or ("POST" if self.flags.keys() & {"--raw-field", "--field", "--input"} else "GET")

    def write(self, kind, number, **more):
        self.writes.append({"write": kind, "change": number, **more})

    def change(self, reference):
        number = str(reference).rstrip("/").rsplit("/", 1)[-1].lstrip("!#")
        if number not in self.state["changes"]:
            raise Failed(f"no change {reference}: 404 not found (HTTP 404)")
        return self.state["changes"][number]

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

    def of_branch(self, branch):
        return [change for change in self.state["changes"].values() if change["source"] == branch]


# ---------------------------------------------------------------- glab


def _mr_url(state, change):
    return f"{GITLAB}/{state['project']}/-/merge_requests/{change['id']}"


def _job_answer(state, job):
    return {"id": job["id"], "name": job["name"], "status": job["status"], "web_url": f"{GITLAB}/{state['project']}/-/jobs/{job['id']}"}


def _merge_request(call, change):
    state, heads = call.state, _branches(call.state)
    pipeline, head, base = _pipeline(state, change), heads.get(change["source"], ""), heads.get(change["target"], "")
    answer = {"iid": int(change["id"]), "state": change["state"], "draft": change["draft"], "sha": head,
              "title": ("Draft: " if change["draft"] else "") + change["title"], "description": change["body"],
              "web_url": _mr_url(state, change), "source_branch": change["source"], "target_branch": change["target"],
              "author": {"username": change["author"]}, "source_project_id": 2 if change["fork"] else 1, "target_project_id": 1,
              "diff_refs": {"base_sha": base, "start_sha": base, "head_sha": head}, "head_pipeline": None}
    if pipeline:
        answer["head_pipeline"] = {"id": pipeline["id"], "project_id": 1, "sha": pipeline["sha"], "ref": change["source"],
                                   "status": _automatic_status(state, pipeline),
                                   "web_url": f"{GITLAB}/{state['project']}/-/pipelines/{pipeline['id']}"}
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


def _start_job(call, ident, action):
    state = call.state
    pipeline, job = _find_job(state, ident)
    if not state["may_start"]:
        raise Failed("glab: 403 Forbidden (HTTP 403)")
    if action == "play" and job["status"] != "manual":
        raise Failed("glab: 400 Bad request - Unplayable Job (HTTP 400)")
    if action == "retry":
        if job["status"] not in FINAL:
            raise Failed("glab: 403 Forbidden - Job is not retryable (HTTP 403)")
        job["retried"] = True
        job = {"id": _new_id(state), "name": job["name"]}
        pipeline["jobs"].append(job)
    job.update(status="running", log="", reads_left=state["reads_of_a_run"])
    number = next((change["id"] for change in state["changes"].values() if _pipeline(state, change) is pipeline), "")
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
    if path == "graphql":
        change = call.change(call.fields()["iid"])
        nodes = [{"id": f"gid://gitlab/Note/{note['id']}", "author": {"id": note["author"]}, "lastEditedBy": None} for note in change["notes"]]
        return {"data": {"project": {"mergeRequest": {"notes": {"nodes": nodes, "pageInfo": {"hasNextPage": False}}}}}}
    if path == "user":
        return {"id": 1, "username": state["login"]}
    if path == "users":
        return [{"id": 1, "username": query.get("username", "")}]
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
        return [_gitlab_note(state, change, note) for note in change["notes"]]
    if found := re.fullmatch(r"pipelines/(\d+)/jobs", rest or ""):
        pipeline = next((item for item in state["pipelines"].values() if str(item["id"]) == found[1]), None)
        if pipeline:
            return [_job_answer(state, job) for job in _read_jobs(state, pipeline) if not job.get("retried")]
    if (found := re.fullmatch(r"jobs/(\d+)/(play|retry)", rest or "")) and method == "POST":
        return _start_job(call, *found.groups())
    if (found := re.fullmatch(r"jobs/(\d+)(/trace)?", rest or "")) and method == "GET":
        return _trace(state, found[1]) if found[2] else _job_answer(state, _find_job(state, found[1])[1])
    raise Failed(f"the scripted forge has no {method} {path}")


def glab(call):
    words = call.words
    if words[:2] == ["auth", "status"]:
        return f"Logged in to gitlab.test as {call.state['login']}\n"
    if words[:1] == ["api"] and len(words) == 2:
        return _glab_api(call)
    if words[:2] == ["mr", "view"] and len(words) == 3:
        return _merge_request(call, call.change(words[2]))
    if words[:2] == ["mr", "list"] and call.flag("--source-branch"):
        return [_merge_request(call, change) for change in call.of_branch(call.flag("--source-branch"))]
    if words[:2] == ["mr", "update"] and len(words) == 3 and len(call.flags.keys() & {"--ready", "--draft"}) == 1:
        call.set_draft(call.change(words[2]), "--draft" in call.flags)
        return f"updated !{words[2]}\n"
    if words[:2] == ["mr", "diff"] and len(words) == 3:
        change = call.change(words[2])
        return _git(call.state, "diff", f"{change['target']}...{change['source']}")
    if words[:2] == ["ci", "trace"] and len(words) == 3:
        return _trace(call.state, words[2])
    raise Failed(f"the scripted forge has no glab {' '.join(words)}")


# ---------------------------------------------------------------- gh


def _checks(call, pipeline):
    """A job that nobody started leaves no check run."""
    checks = []
    for job in pipeline["jobs"] if pipeline else []:
        if job["status"] != "manual":
            done = job["status"] in FINAL
            word = {"success": "success", "failed": "failure", "canceled": "cancelled"}.get(job["status"])
            checks.append({"id": job["id"], "name": job["name"], "status": "completed" if done else "in_progress", "conclusion": word,
                           "html_url": f"{GITHUB}/{call.state['project']}/actions/runs/{pipeline['id']}/job/{job['id']}"})
    return checks


def _pull_request(call, change):
    state, heads, pipeline = call.state, _branches(call.state), _pipeline(call.state, change)
    answer = {"number": int(change["id"]), "url": f"{GITHUB}/{state['project']}/pull/{change['id']}", "title": change["title"],
              "body": change["body"], "state": {"opened": "OPEN"}.get(change["state"], change["state"].upper()), "isDraft": change["draft"],
              "headRefName": change["source"], "baseRefName": change["target"], "headRefOid": heads.get(change["source"], ""),
              "baseRefOid": heads.get(change["target"], ""), "isCrossRepository": change["fork"],
              "headRepository": {"nameWithOwner": state["project"]}, "author": {"login": change["author"]},
              "statusCheckRollup": [{"name": check["name"], "status": check["status"].upper(), "conclusion": (check["conclusion"] or "").upper()}
                                    for check in _checks(call, pipeline)]}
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
    if path == "graphql":
        nodes = [{"databaseId": note["id"], "lastEditedAt": None} for note in call.change(call.fields()["number"])["notes"]]
        return {"data": {"repository": {"pullRequest": {"comments": {"nodes": nodes, "pageInfo": {"hasNextPage": False}}}}}}
    if (found := re.fullmatch(r"repos/[^/]+/[^/]+/commits/(\w+)/check-runs", path)) and method == "GET":
        pipeline = state["pipelines"].get(found[1])
        if pipeline:
            _read_jobs(state, pipeline)
        checks = _checks(call, pipeline)
        return {"total_count": len(checks), "check_runs": checks}
    if found := re.fullmatch(r"repos/[^/]+/[^/]+/issues/(\d+)/comments", path):
        change = call.change(found[1])
        if method == "POST":
            return _github_note(state, change, call.add_note(change, call.fields()["body"]))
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
    if words[:2] == ["pr", "view"] and len(words) == 3:
        return _pull_request(call, call.change(words[2]))
    if words[:2] == ["pr", "list"] and call.flag("--head"):
        return [_pull_request(call, change) for change in call.of_branch(call.flag("--head"))]
    if words[:2] == ["pr", "ready"] and len(words) == 3:
        call.set_draft(call.change(words[2]), "--undo" in call.flags)
        return ""
    if words[:2] == ["pr", "edit"] and len(words) == 3 and call.flag("--body-file") == "-":
        call.set_body(call.change(words[2]), call.read_stdin())
        return ""
    if words[:2] == ["pr", "diff"] and len(words) == 3:
        change = call.change(words[2])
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
                f'@echo off\nsetlocal EnableDelayedExpansion\nset "{LINE}=!cmdcmdline!"\n"{python}" "{script}" "{home}" {tool} %*\nexit !errorlevel!\n',
                encoding="utf-8", newline="\r\n")
    return bin_folder


def main(folder, tool, *args):
    args = _arguments(tool, args)
    store, failure, out, call = Store(folder), None, "", None
    with store.edit() as state:
        origin = _branches(state)
        try:
            call = Call(state, args)
            out = {"gh": gh, "glab": glab}[tool](call)
        except Failed as error:
            failure = str(error)
        store.record({"tool": tool, "args": list(args), "stdin": call.stdin if call else None, "origin": origin,
                      "exit": 1 if failure else 0, "error": failure, "writes": call.writes if call else []})
    sys.stdout.buffer.write((out if isinstance(out, str) else json.dumps(out)).encode("utf-8"))
    if failure:
        sys.stderr.write(failure)
    return 1 if failure else 0


# ---------------------------------------------------------------- the handle of the test


class ScriptedForge:
    """Reads and steers the forge from a test. Numbers of changes are strings."""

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
        return self.state()["changes"][number]

    def add_change(self, number, *, source, target, author=None, draft=True, fork=False, stays_ready=False):
        """`stays_ready`: the forge accepts a Draft write and leaves the change Ready."""
        with self._store.edit() as state:
            state["changes"][number] = {"id": number, "source": source, "target": target, "author": author or state["login"], "draft": draft,
                                        "fork": fork, "stays_ready": stays_ready, "state": "opened", "title": f"Change {number}",
                                        "body": "", "notes": []}

    def edit_change(self, number, **fields):
        with self._store.edit() as state:
            unknown = set(fields) - set(state["changes"][number])
            assert not unknown, f"a change has no {unknown}"
            state["changes"][number].update(fields)

    def set_job(self, number, name, status):
        """Set the newest run of a job on the head commit; None takes the job out of the pipeline."""
        with self._store.edit() as state:
            pipeline = _pipeline(state, state["changes"][number])
            old = [job for job in pipeline["jobs"] if job["name"] == name]
            if status is None:
                pipeline["jobs"] = [job for job in pipeline["jobs"] if job["name"] != name]
            elif old:
                old[-1]["status"] = status
                old[-1].pop("reads_left", None)
            else:
                pipeline["jobs"].append({"id": _new_id(state), "name": name, "status": status, "log": ""})

    def add_rule(self, job, path, text, message):
        """The job fails with `message` in its log while the file `path` of the commit holds `text`."""
        with self._store.edit() as state:
            state["rules"].append({"job": job, "path": path, "text": text, "message": message})

    def may_start(self, allowed):
        with self._store.edit() as state:
            state["may_start"] = allowed


def install_scripted_forge(folder, origin, environ, *, jobs=None, login="dev", project="acme/widgets", reads_of_a_run=2):
    """Make the forge of the bare repository `origin` in the new folder `folder`, put its gh and glab first on the PATH
    of `environ`, and answer its handle. `jobs`: job name to `automatic` (passes at once) or `manual` (optional)."""
    folder = Path(folder).resolve()
    folder.mkdir(parents=True)
    state = {"origin": str(origin), "login": login, "project": project, "last_id": 100, "may_start": True, "reads_of_a_run": reads_of_a_run,
             "jobs": jobs or {"lint": "automatic", "full-build": "manual"}, "rules": [], "changes": {}, "pipelines": {}}
    (folder / "state.json").write_text(json.dumps(state), encoding="utf-8")
    environ["PATH"] = os.pathsep.join([str(_write_launchers(folder)), environ["PATH"]])
    return ScriptedForge(folder)


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
