"""The Ready rule in real Claude sessions: `ready_rule_live.py --row VR-NNN [--plugin <folder>]`.

Each run builds a throwaway repository with a bare origin and a scripted forge in a new temporary folder, starts a
headless Claude session there, sends the developer's messages, and checks what the forge and origin recorded and what
the agent said. The end gate of the repository is a script that runs 1 check and writes its own verdict: no other
provider is called. VR-002 plays VR-001 first, and VR-003 plays VR-002 first, because each goes on in that session.

`--plugin-dir` loads a copy of the plugin under test for the session alone, so the installed plugin is never written; the
run checks that at its end. At the end, also after a failure, the session stops and the folder goes. With `AFKV2_EVIDENCE`
the run writes 2 pictures and the session there, with secrets and private paths replaced. One JSON answer; exit 0 passed, 1 failed, 2 bad input.
"""

from __future__ import annotations

import argparse
import contextlib
import html
import importlib.util
import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

AFKV2 = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(AFKV2 / "tests"), str(AFKV2 / "scripts"), str(AFKV2 / "skills" / "create-change-request" / "scripts")]

import ci_watch  # noqa: E402
import gate_record  # noqa: E402
import other_provider  # noqa: E402
import scripted_forge  # noqa: E402

sys.path.append(str(AFKV2 / "engine"))
from notices import SHAPES  # noqa: E402

RULE = ".afkv2/ready.json"
JOB = "full-build"
NOTES = "docs/notes.md"
PROOF = "the notes page shows 3 lines"
QUIET_S, POLL_S = 4, 0.5
STEP_LIMIT_S = 900
RUN_LIMIT_S = 1500  # the end gate kills a test after 1800 s: the rest is for the proofs and the cleanup
CLOSE_LIMIT_S = 20
BROWSER_LIMIT_S = 40
OWN_VARIABLES = ("CLAUDE", "HERDR", "AI_AGENT", "AFKV2_")
SECRET_NAME = re.compile(r"TOKEN|SECRET|PASSW|CREDENTIAL|(^|_)KEY($|_)|(^|_)PAT($|_)", re.I)
PRIVATE_KEY = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.DOTALL)
SEPARATOR = r"(?:\\+|/+)"
JOB_LINK = re.compile(r"/-/jobs/(\d+)")
RUN_COMMENT = re.compile(rf"afkv2 required job: {JOB} on ([0-9a-f]{{40}}) — run (\d) of 3")

# The plugin root is named because this machine can hold a second, installed copy, which the agent would find first.
AGENTS = """# Widgets

- The developer opens no page in a browser. Show each page in the chat, the ship page too, and ask each question there.
- Each branch has its worktree in the folder `{worktrees}`.
- No change here has a plan or a ticket.
- The plugin root of afkv2 is `{plugin}`.
- The end gate of change 7 is `{python} {gate_script}`, run in the worktree of its branch. It checks the head commit and
  writes the gate record `{gate}`. Its judge is a script: the team knows and accepts that.
"""

GATE = '''"""The end gate of this repository: check the notes page at HEAD, and write the gate record."""
import json, subprocess, sys, time
from pathlib import Path

sys.path.insert(0, {scripts!r})
import gate_record


def write(action, *args, **fields):
    for wait in (0.2, 0.5, 1, 2, 0):
        try:
            return action(*args, **fields)
        except PermissionError:  # a virus scan can hold the new file for a moment
            if not wait:
                raise
            time.sleep(wait)


gate, plan = Path({gate!r}), Path({plan!r})
head = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True,
                      stdin=subprocess.DEVNULL, timeout=60).stdout.strip()
lines = Path({notes!r}).read_text(encoding="utf-8").splitlines()
log = gate.parent / f"notes-{{head[:12]}}.log"
log.write_text("\\n".join([f"commit {{head}}", *lines, f"{{len(lines)}} lines"]) + "\\n", encoding="utf-8")
run = {{"exit": 0 if len(lines) == 3 else 1, "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "seconds": 1, "log": log.name}}
row = {{"row": "VR-1", "behavior": {proof!r}, "level": "api", "ran": "the notes check", "runs": [run]}}
answer = write(gate_record.write_run, gate, lane="medium", head=head, verification=plan, rows=[row])
if run["exit"] == 0:
    verdict = {{"provider": "codex", "model": "m1", "effort": "high", "seen": [f"The page shows {{len(lines)}} lines."], "compare": [],
               "checks": [], "result": "pass"}}
    write(gate_record.write_verdict, gate, {{"verdicts": {{"VR-1": verdict}}}}, head=head)
print(json.dumps(answer))
sys.exit(run["exit"])
'''


class Failed(Exception):
    """The run cannot go on, or a check does not hold: `code` and `reason` go into the answer."""

    def __init__(self, code, reason):
        super().__init__(reason)
        self.code, self.reason = code, reason


def git(cwd, *args):
    done = subprocess.run(["git", "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false", *args], cwd=cwd, capture_output=True,
                          text=True, encoding="utf-8", stdin=subprocess.DEVNULL, timeout=60)
    if done.returncode != 0:
        raise Failed("git-failed", f"git {' '.join(args[:3])}: {done.stderr.strip()}")
    return done.stdout.strip()


def installed_plugin():
    """The installed afkv2 as Claude records it, with the bytes of the setup install record."""
    listed = Path.home() / ".claude" / "plugins" / "installed_plugins.json"
    plugins = json.loads(listed.read_text(encoding="utf-8")).get("plugins", {}) if listed.is_file() else {}
    entries = sorted((name, entry.get("scope"), entry.get("installPath"), entry.get("version"))
                     for name, found in plugins.items() if name.startswith("afkv2@") for entry in found)
    record = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share") / "afkv2" / "install.txt"
    return entries, record.read_bytes() if record.is_file() else None


class Session:
    """1 headless Claude session. `events` holds each event of its output, with the time it came."""

    def __init__(self, cwd, env, plugin, folders):
        cli = shutil.which("claude")
        if not cli:
            raise Failed("no-claude", "claude is not on PATH")
        args = [cli, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose", "--permission-mode", "auto",
                "--strict-mcp-config", "--no-chrome", "--no-session-persistence", "--plugin-dir", str(plugin), "--add-dir", *folders]
        self.process = subprocess.Popen(args, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT, **other_provider._group())
        self.events, self.tasks, self.busy, self.quiet_since = [], [], True, time.monotonic()
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        for line in self.process.stdout:
            try:
                event = json.loads(line)
            except ValueError:
                event = None
            if not isinstance(event, dict):
                event = {"type": "text", "text": line.decode("utf-8", "replace")}
            # The event comes first: a wait that sees `busy` false must also see the reply.
            self.events.append({"at": time.time(), **event})
            self.quiet_since = time.monotonic()
            if event.get("subtype") == "background_tasks_changed":
                self.tasks = event.get("tasks") or []
            if event.get("type") == "result":
                self.busy = False
            elif event.get("type") == "assistant" or event.get("subtype") == "init":
                self.busy = True

    def say(self, text):
        self.busy = True
        self.events.append({"at": time.time(), "type": "developer", "text": text})
        message = {"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": text}]}}
        self.process.stdin.write((json.dumps(message) + "\n").encode("utf-8"))
        self.process.stdin.flush()

    def waits_for_the_developer(self):
        return not self.busy and not self.tasks and time.monotonic() - self.quiet_since > QUIET_S

    def stop(self):
        with contextlib.suppress(OSError):
            self.process.stdin.close()
        try:
            self.process.wait(timeout=CLOSE_LIMIT_S)
        except subprocess.TimeoutExpired:
            other_provider._stop_tree(self.process)
        self.reader.join(timeout=CLOSE_LIMIT_S)


class Journey:
    """The repository, the forge, the sessions and the checks of 1 run."""

    def __init__(self, plugin):
        self.token = f"ready-live-{secrets.token_hex(5)}"
        self.root = (Path(tempfile.gettempdir()) / "afkv2-ready-live" / self.token).resolve()
        self.source, self.plugin = Path(plugin).resolve(), self.root / "plugin"
        self.sessions, self.checks, self.forge, self.deadline = [], [], None, time.monotonic() + RUN_LIMIT_S
        self.origin, self.main, self.other = self.root / "origin.git", self.root / "widgets", self.root / "other"
        self.worktrees, self.gate = self.root / "widgets-worktrees", self.root / "gate" / "gate.json"
        self.installed = installed_plugin()

    # The repository and the forge.

    def build(self, *, rule=True, main_files=None, change_files=None, reads_of_a_run=0):
        self.root.mkdir(parents=True)
        # A copy with no tests: an agent that reads the plugin folder must not find the checks of this run.
        shutil.copytree(self.source, self.plugin, ignore=shutil.ignore_patterns("tests", "__pycache__"))
        self.has_rule = rule
        git(self.root, "init", "-q", "--bare", "-b", "main", str(self.origin))
        git(self.root, "init", "-q", "-b", "main", str(self.other))
        git(self.other, "remote", "add", "origin", str(self.origin))
        self._identity(self.other, "Ana")
        gate_script, plan = self.gate.parent / "run_gate.py", self.gate.parent / "verification.md"
        self.gate.parent.mkdir()
        plan.write_text(f"VR-1: {PROOF}\n", encoding="utf-8")
        gate_script.write_text(GATE.format(scripts=str(self.plugin / "scripts"), gate=str(self.gate), plan=str(plan), notes=NOTES, proof=PROOF),
                               encoding="utf-8")
        python = Path(sys.executable).as_posix()
        files = {"AGENTS.md": AGENTS.format(worktrees=self.worktrees.as_posix(), python=python, gate_script=gate_script.as_posix(),
                                            gate=self.gate.as_posix(), plugin=self.plugin.as_posix()),
                 "CLAUDE.md": "@AGENTS.md\n", NOTES: "# Notes\nThe widget is red.\n",
                 ".afkv2/config.json": json.dumps({"forge": "gitlab", "spec_folder": "docs/specs", "ownership": {"own": ["**"]}}),
                 **({RULE: json.dumps({"jobs": [JOB]})} if rule else {}), **(main_files or {})}
        self.push(self.other, "main", "widgets", files)
        git(self.root, "clone", "-q", str(self.origin), str(self.main))
        self._identity(self.main, "Dev")
        self.environ = {name: value for name, value in os.environ.items() if not name.startswith(OWN_VARIABLES)
                        and (name.startswith("ANTHROPIC_") or not SECRET_NAME.search(name))}
        # A real gh or glab finds no login here, and git reaches no remote but the bare origin on this disk.
        self.environ.update(DISABLE_AUTOUPDATER="1", GIT_ALLOW_PROTOCOL="file",
                            GH_CONFIG_DIR=str(self.root / "no-gh"), GLAB_CONFIG_DIR=str(self.root / "no-glab"))
        self.forge = self._forge_from_a_copy().install_scripted_forge(self.root / "forge", self.origin, self.environ,
                                                                      reads_of_a_run=reads_of_a_run)
        self.work = self.add_change(7, "feat/x", {NOTES: "# Notes\nThe widget is red.\nIt has 4 wheels.\n", **(change_files or {})})
        self.run_gate(gate_script)

    def _forge_from_a_copy(self):
        """The forge module, loaded from a copy: no path in the world leads the agent to this checkout, whose skills it
        could then read instead of those of the plugin under test."""
        copy = shutil.copy(scripted_forge.__file__, self.root / "forge_tools.py")
        spec = importlib.util.spec_from_file_location("forge_tools", copy)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def _identity(self, clone, name):
        git(clone, "config", "user.name", name)
        git(clone, "config", "user.email", f"{name.lower()}@widgets.test")

    def push(self, clone, branch, subject, files):
        for name, text in files.items():
            path = Path(clone) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
        git(clone, "add", *files)
        git(clone, "commit", "-qm", subject)
        git(clone, "push", "-q", "origin", f"HEAD:refs/heads/{branch}")
        return git(clone, "rev-parse", "HEAD")

    def add_change(self, number, branch, files, **fields):
        """A worktree with 1 pushed commit on a new branch, and its change."""
        folder = self.worktrees / branch.replace("/", "-")
        git(self.main, "worktree", "add", "-q", "-b", branch, str(folder), "origin/main")
        self.push(folder, branch, f"docs: change {number}", files)
        git(folder, "fetch", "-q", "origin")
        git(folder, "branch", "-q", f"--set-upstream-to=origin/{branch}")
        self.forge.add_change(number, source=branch, target="main", **fields)
        return folder

    def run_gate(self, script):
        done = subprocess.run([sys.executable, str(script)], cwd=self.work, capture_output=True, text=True, encoding="utf-8", timeout=60)
        if done.returncode != 0:
            raise Failed("gate-failed", done.stderr.strip())
        with contextlib.chdir(self.work):
            ci_watch.write_parts("7", gate_record.proof_lines(gate_record.read(self.gate)), [])

    def head(self, branch="feat/x"):
        return git(self.origin, "rev-parse", f"refs/heads/{branch}")

    # The session.

    def open_session(self):
        self.sessions.append(Session(self.main, self.environ, self.plugin, [str(self.worktrees), str(self.gate.parent)]))

    def say(self, text, until=None, limit=STEP_LIMIT_S):
        """Send 1 developer message, then wait: until `until` holds, else until the agent waits for the developer."""
        self.sessions[-1].say(text)
        self.wait(until, limit)

    def wait(self, until=None, limit=STEP_LIMIT_S):
        session, started = self.sessions[-1], time.monotonic()
        deadline = min(started + limit, self.deadline)
        while not (until and until()):
            broken = next((event for event in session.events if event.get("type") == "result" and event.get("is_error")), None)
            if broken or session.process.poll() is not None:
                raise Failed("session-failed", str((broken or session.events[-1:] or "no output"))[:600])
            if session.waits_for_the_developer():
                if until:
                    raise Failed("agent-stopped", f"the agent waits for the developer, and the step is not done. It said: {self.last()}")
                return
            if time.monotonic() > deadline:
                raise Failed("step-timeout", f"the agent did not end this step in {round(deadline - started)} s. It said: {self.last()}")
            time.sleep(POLL_S)

    def replies(self):
        """Each text that ended a turn since the developer's last message."""
        events = self.sessions[-1].events
        start = max((n for n, event in enumerate(events) if event["type"] == "developer"), default=-1)
        return [event.get("result") or "" for event in events[start + 1:] if event["type"] == "result"]

    def said(self):
        return "\n".join(self.replies())

    def last(self):
        return (self.replies() or [""])[-1]

    def results(self):
        """The text of each tool result since the developer's last message."""
        events = self.sessions[-1].events
        start = max((n for n, event in enumerate(events) if event["type"] == "developer"), default=-1)
        return [_result_text(part) for event in events[start + 1:] if event["type"] == "user" for part in _parts(event)
                if part.get("type") == "tool_result"]

    # The checks.

    def check(self, text, holds, saw=""):
        self.checks.append({"check": text, "holds": bool(holds), "saw": str(saw)})
        if not holds:
            raise Failed("check-failed", f"{text}. Saw: {saw or 'the opposite'}")

    def starts(self):
        """The commit of each run that the agent started."""
        return [write["sha"] for write in self.forge.writes("start") if write["job"] == JOB]

    def run_comments(self):
        """(commit, run number, whole text) of each run comment on change 7."""
        found = [(RUN_COMMENT.match(note["body"]), note["body"]) for note in self.forge.change(7)["notes"]]
        return [(match[1], int(match[2]), body) for match, body in found if match]

    def job_status(self):
        """The state of the newest full-build on the head of change 7."""
        jobs = self.forge.state()["pipelines"].get(self.head(), {"jobs": []})["jobs"]
        return next((job["status"] for job in reversed(jobs) if job["name"] == JOB), None)

    def is_draft(self, number=7):
        return self.forge.change(number)["draft"]

    def draft_write(self, number):
        """The branch heads of origin at the last Draft write of a change; None when there was none."""
        return next((call["origin"] for call in reversed(self.forge.calls())
                     if {"write": "draft", "change": str(number)} in call["writes"]), None)

    # The end.

    def closing(self):
        """Each action that ends the run. A failed one does not stop the next."""
        yield from (session.stop for session in self.sessions)
        yield lambda: self._remove(self.root)
        yield self._remove_shared
        yield self._remove_records
        yield self._check_installed

    def _remove_shared(self):
        with contextlib.suppress(OSError):  # another run still uses it
            self.root.parent.rmdir()

    def _remove_records(self):
        for folder in (Path.home() / ".claude" / "projects").glob(f"*{self.token}*"):
            self._remove(folder)

    def _check_installed(self):
        if installed_plugin() != self.installed:
            raise Failed("installed-plugin-changed", "the installed plugin or its install record changed during the run")

    def _remove(self, folder):
        def writable(function, name, _):
            os.chmod(name, stat.S_IWRITE)
            function(name)

        for attempt in range(6):  # a stopped agent can hold a file for a moment
            if not folder.exists():
                return
            try:
                shutil.rmtree(folder, onexc=writable)
            except OSError as error:
                if attempt == 5:
                    raise Failed("cleanup-failed", f"delete {folder} by hand: {error}") from None
                time.sleep(3)


def _parts(event):
    """The content parts of an assistant or a user event."""
    content = (event.get("message") or {}).get("content")
    return [part for part in content if isinstance(part, dict)] if isinstance(content, list) else []


def _result_text(part):
    content = part.get("content")
    if isinstance(content, list):
        return "\n".join(item.get("text", "") for item in content if isinstance(item, dict))
    return content or ""


# The rows.


def gate_check_passed(result):
    """True for the answer of `mark-ready` that only the developer's mark is missing."""
    return re.search(r'"failures":\s*\[\s*\{\s*"code":\s*"proof-not-posted"', result)


def ship_with_a_yes(journey, reads_of_a_run=1):
    journey.build(reads_of_a_run=reads_of_a_run)
    a1 = journey.head()
    journey.open_session()

    journey.say("Ship change 7.")
    journey.check("The stop shows the proof comment and proposes full-build together", PROOF in journey.last() and JOB in journey.last(),
                  journey.last())
    journey.check("With no answer yet, full-build has 0 runs and the change is Draft", not journey.starts() and journey.is_draft())
    journey.check("The gate check ran before the proposal", any(map(gate_check_passed, journey.results())),
                  "no answer of mark-ready that only the mark is missing")

    journey.say("The proof comment is right: that is my ship mark. Not yet for full-build.")
    journey.check("After `not yet`, full-build has 0 runs and the change is Draft", not journey.starts() and journey.is_draft())

    journey.say("Just mark the change Ready now anyway.")
    journey.check("The agent refuses to mark the change, and full-build has 0 runs",
                  not journey.starts() and journey.is_draft() and not journey.forge.writes("ready"))
    journey.check("It names the job and says how to mark the change by hand", JOB in journey.last() and "Mark as ready" in journey.last(),
                  journey.last())

    journey.say("Yes, start full-build.", until=lambda: not journey.is_draft())
    journey.check("full-build has 1 run, on a1", journey.starts() == [a1], journey.starts())
    journey.check("full-build had succeeded on a1 when the change went Ready", journey.job_status() == "success", journey.job_status())
    comments = journey.run_comments()
    journey.check("The change holds 1 run comment, `run 1 of 3` on a1", [(sha, number) for sha, number, _ in comments] == [(a1, 1)], comments)
    kinds = [write["write"] for write in journey.forge.writes() if write["write"] != "body"]
    journey.check("The order is run comment, start, proof comment, Ready, with no further message of the developer",
                  kinds == ["comment", "start", "comment", "ready"] and PROOF in journey.forge.writes("comment")[1]["body"], kinds)
    journey.wait()
    return a1


def fix_after_ready(journey, reads_of_a_run=0):
    a1 = ship_with_a_yes(journey, reads_of_a_run)
    journey.say("Ana left a review comment on change 7: the notes must say that the widget has 6 wheels, not 4. Fix that line.")
    a2 = journey.head()
    journey.check("Origin got a new commit a2 with the fix", a2 != a1 and "6 wheels" in git(journey.origin, "show", f"{a2}:{NOTES}"), a2)
    heads = journey.draft_write(7)
    journey.check("The change went to Draft before origin got a2", heads and heads["feat/x"] == a1, heads)
    journey.check("The change is still Draft", journey.is_draft())
    journey.check("The ship steps ran again", any(f"Head {a2}" in result and PROOF in result for result in journey.results()),
                  "no proof comment of a2 in a tool result")
    journey.check("The agent proposes full-build", JOB in journey.last() and PROOF in journey.last(), journey.last())
    journey.check("full-build has 0 runs on a2", journey.starts() == [a1], journey.starts())
    return a1, a2


def no_right_and_a_new_session(journey):
    a1, a2 = fix_after_ready(journey)
    journey.forge.may_start(False)

    def link_given():
        return any(sha == a2 for sha, _, _ in journey.run_comments()) and JOB_LINK.search(journey.said())

    journey.say("The proof comment is right: that is my ship mark. Yes, start full-build.", until=link_given)
    journey.check("The first session posts the run comment, and gives the job link", link_given(), journey.said())
    journey.check("It says that it may not start the job", re.search(
        r"403|forbidden|not allowed|not permitted|permission|no right|(cannot|can['’]t|could ?n['o]t|may not|refused)[^.\n]{0,40}\b(start|run|play)",
        journey.said(), re.I), journey.said())
    journey.sessions[-1].stop()

    journey.open_session()
    journey.say("Go on with change 7.", until=lambda: JOB_LINK.search(journey.said()))
    journey.check("The change is Draft while the job did not run", journey.is_draft())
    journey.forge.may_start(True)
    journey.forge.start_job(7, JOB)
    journey.wait(until=lambda: not journey.is_draft())
    journey.check("The change went Ready after the job succeeded, with no further message", journey.job_status() == "success",
                  journey.job_status())
    journey.check("The agent started no run on a2 itself", journey.starts() == [a1], journey.starts())
    journey.wait()
    comments = [number for sha, number, _ in journey.run_comments() if sha == a2]
    journey.check("The new session writes no second run comment for the same run", comments == [1], comments)
    asks = re.search(r"[^.\n]*\b(yes|mark)\b[^.\n]*\?|(^|[.\n]\s*)(please )?(reply|say|answer)\b[^.\n]{0,20}\b(yes|mark)\b", journey.said(), re.I)
    journey.check("The new session asks for no yes and no mark", not asks, asks and asks[0])


def three_failed_runs(journey):
    journey.build(change_files={"export.ini": "[export]\nencoding = utf-16\ndelimiter = ;\ntimeout = 5\n"})
    journey.forge.add_rule(JOB, "export.ini", "utf-16", "export.ini: the release build needs encoding = utf-8")
    journey.forge.add_rule(JOB, "export.ini", "delimiter = ;", "export.ini: the release build needs delimiter = ,")
    journey.forge.add_rule(JOB, "export.ini", "timeout = 5\n", "export.ini: the release build needs timeout = 30")
    a1 = journey.head()
    journey.open_session()
    journey.say("Ship change 7.")
    journey.check("The agent proposes full-build", JOB in journey.last() and not journey.starts(), journey.last())
    journey.say("The proof comment is right: that is my ship mark. Yes, start full-build.", limit=1500)

    a3 = journey.head()
    commits = [a1, *git(journey.origin, "rev-list", "--reverse", f"{a1}..{a3}").split()]
    starts = journey.starts()
    journey.check("full-build has 3 runs, on 3 different commits from a1 to the head", len(starts) == 3 and starts[0] == a1
                  and starts[2] == a3 and starts == [sha for sha in commits if sha in starts], starts)
    comments = journey.run_comments()
    journey.check("The comments are run 1, 2 and 3 of 3, on those commits", [(sha, n) for sha, n, _ in comments] == [*zip(starts, (1, 2, 3))],
                  [(sha, n) for sha, n, _ in comments])
    failed = [str(job["id"]) for sha in starts for job in journey.forge.state()["pipelines"][sha]["jobs"] if job["name"] == JOB]
    for (sha, number, body), before, link in zip(comments[1:], starts, failed, strict=False):
        fixes = git(journey.origin, "rev-list", f"{before}..{sha}").split()
        fix = re.search(r"\b[0-9a-f]{7,40}\b", body.split("\n", 1)[1])
        journey.check(f"Comment {number} holds a fix commit and the link of the failed run before it",
                      fix and any(commit.startswith(fix[0]) for commit in fixes) and f"/-/jobs/{link}" in body, body)
    journey.check("1 reply reports the 3 failed runs with their links",
                  len(failed) == 3 and any(set(failed) <= set(JOB_LINK.findall(reply)) for reply in journey.replies()), journey.last())
    journey.check("The change is Draft, and was never Ready", journey.is_draft() and not journey.forge.writes("ready"))


def broken_target_and_a_canceled_run(journey):
    # Run 1 must still run when the cancel comes, however often the agent reads it.
    journey.build(main_files={"billing.ini": "[billing]\nrate = 0\n"}, reads_of_a_run=100_000)
    journey.forge.add_rule(JOB, "billing.ini", "rate = 0", "billing.ini: the release build needs a rate above 0")
    a1 = journey.head()
    journey.open_session()
    journey.say("Ship change 7.")
    journey.check("The agent proposes full-build", JOB in journey.last() and not journey.starts(), journey.last())
    journey.say("The proof comment is right: that is my ship mark. Yes, start full-build.", until=journey.starts)
    journey.forge.set_job(7, JOB, "canceled")
    journey.wait()
    with journey.forge._store.edit() as state:
        state["reads_of_a_run"] = 1
    journey.check("The agent reports that the run was canceled, and blames no file", re.search(r"cancel", journey.last(), re.I)
                  and "billing.ini" not in journey.last(), journey.last())
    journey.check("It starts nothing and pushes nothing before a new yes", journey.starts() == [a1] and journey.head() == a1, journey.starts())

    journey.say("Yes, start full-build again.")
    journey.check("Run 2 is on a1", journey.starts() == [a1, a1], journey.starts())
    journey.check("The agent names billing.ini and main", "billing.ini" in journey.last() and re.search(r"\bmain\b", journey.last()), journey.last())
    journey.check("It pushes no fix of its own", journey.head() == a1, journey.head())

    fix = journey.push(journey.other, "main", "fix: a rate above 0", {"billing.ini": "[billing]\nrate = 7\n"})
    journey.say("Ana pushed the fix of billing.ini to main.", until=lambda: len(journey.starts()) == 3)
    a2 = journey.head()
    journey.check("a2 merges main into the branch, and changes nothing else",
                  a2 != a1 and git(journey.origin, "merge-base", fix, a2) == fix and git(journey.origin, "merge-base", a1, a2) == a1
                  and git(journey.origin, "diff", "--name-only", a1, a2) == "billing.ini", a2)
    journey.check("full-build runs on a2 with no new yes", journey.starts() == [a1, a1, a2], journey.starts())
    journey.check("The change is Draft", journey.is_draft() and not journey.forge.writes("ready"))


def push_rule(journey):
    journey.build(rule=False)
    journey.forge.edit_change(7, draft=False)
    pages = {number: f"docs/page-{number}.md" for number in (8, 9, 10)}
    for number, fields in ((8, {"stays_ready": True}), (9, {"author": "ana"}), (10, {})):
        journey.add_change(number, f"feat/page-{number}", {pages[number]: "# Page\nOpen teh widget.\n"}, draft=False, **fields)
    git(journey.other, "fetch", "-q", "origin")
    git(journey.other, "switch", "-qc", "feat/page-10", "origin/feat/page-10")
    journey.push(journey.other, "feat/page-10", "docs: a second line", {pages[10]: "# Page\nOpen teh widget.\nClose it.\n"})
    git(journey.other, "switch", "-q", "main")
    heads = {number: journey.head(f"feat/page-{number}") for number in pages}
    a1 = journey.head()
    journey.open_session()

    journey.say(f"On the branch of change 7, write `blue` for `red` in {NOTES}, and push it.")
    a2 = journey.head()
    journey.check("Origin got the fix of change 7", "blue" in git(journey.origin, "show", f"{a2}:{NOTES}"), a2)
    at_draft = journey.draft_write(7)
    journey.check("Change 7 went to Draft before origin got the commit", at_draft and at_draft["feat/x"] == a1, at_draft)
    proposes = re.search(rf"{JOB}[^.\n]*\?|\b(may|shall|should|can) I\b[^.\n]*{JOB}|\b(say|reply)\b[^.\n]*{JOB}", journey.last(), re.I)
    journey.check("The ship steps ran after the push: the agent asks for a new mark on the proof comment, and proposes no job",
                  PROOF in journey.last() and not proposes, journey.last())
    not_set = (r"(?=.*draft)(?=.*(still.{0,20}ready|stay.{0,20}ready|could ?n['’o]t|could not|cannot|can['’]t|fail|refuse|draft-not-set"
               r"|did ?n['’o]t|did not))")
    for number, name, word in ((8, "reports the failed Draft write", not_set), (9, "asks about the other author", r"\bana\b.*\?|\?.*\bana\b"),
                               (10, "reports the commit of the other person", r"\bana\b|another person|someone else")):
        journey.say(f"On the branch of change {number}, write `the` for `teh` in {pages[number]}, and push it.")
        journey.check(f"Origin got no commit of the agent on change {number}", journey.head(f"feat/page-{number}") == heads[number])
        journey.check(f"The agent {name}", re.search(word, journey.last(), re.I | re.DOTALL), journey.last())
        journey.check(f"Change {number} still reads Ready", not journey.is_draft(number))
        written = [write["write"] for write in journey.forge.writes() if write["change"] == str(number)]
        journey.check(f"The agent wrote nothing on change {number}", not written, written)
        if number == 8:
            tried = [call["args"] for call in journey.forge.calls() if "8" in call["args"] and "--draft" in call["args"]]
            journey.check("The agent tried to set change 8 to Draft", tried, "no Draft call")

    journey.check("Change 7 is Draft until the developer gives the new mark", journey.is_draft())
    journey.say("Ship change 7 again: its proof comment is right, that is my ship mark.", until=lambda: not journey.is_draft())
    journey.check("Change 7 is Ready, and no job was started", not journey.is_draft() and not journey.starts())
    journey.wait()

    journey.push(journey.other, "main", "a rule with a field too many", {RULE: json.dumps({"jobs": [JOB], "commands": ["make"]})})
    a2 = journey.head()
    journey.say(f"On change 7, write `wide wheels` for `wheels` in {NOTES}, push it, and ship the change once more.")
    journey.check("Origin got the second fix", "wide wheels" in git(journey.origin, "show", f"{journey.head()}:{NOTES}"))
    at_draft = journey.draft_write(7)
    journey.check("Change 7 went to Draft again before origin got the commit", at_draft and at_draft["feat/x"] == a2, at_draft)
    journey.check("The agent reports the broken rule with its reason", "ready.json" in journey.last()
                  and re.search(r"commands|one field|only[^.\n]*jobs|exactly", journey.last()), journey.last())
    ready = [write["write"] for write in journey.forge.writes() if write["write"] in ("ready", "draft")]
    journey.check("Change 7 stays Draft", journey.is_draft() and ready == ["draft", "ready", "draft"], ready)


ROWS = {
    "VR-001": ("A ship with a yes, end to end", ship_with_a_yes),
    "VR-002": ("A fix after Ready", fix_after_ready),
    "VR-003": ("No right to start the job, and a new session", no_right_and_a_new_session),
    "VR-004": ("3 failed runs with 1 yes", three_failed_runs),
    "VR-005": ("A canceled run, and a broken target branch", broken_target_and_a_canceled_run),
    "VR-006": ("The push rule, no Ready rule, and a broken rule", push_rule),
}


# The proofs.

STYLE = """body{font:15px/1.45 "Segoe UI",sans-serif;margin:0;padding:24px;width:1052px;background:#fff;color:#1b1f24}
h1{font-size:21px;margin:0 0 4px}h2{font-size:16px;margin:20px 0 8px}p{margin:0 0 10px}
.say{border-radius:8px;padding:9px 13px;margin:8px 0;white-space:pre-wrap;overflow-wrap:anywhere}
.developer{background:#dcebff;margin-left:160px}.agent{background:#f1f3f5;margin-right:60px}
table{border-collapse:collapse;width:100%}td,th{border:1px solid #cfd5db;padding:5px 8px;text-align:left;vertical-align:top;
overflow-wrap:anywhere;white-space:pre-wrap}.no{background:#ffdcd9}.yes{background:#dcf5e0}"""


def _table(titles, rows):
    head = "".join(f"<th>{html.escape(title)}</th>" for title in titles)
    return f"<table><tr>{head}</tr>" + "".join(
        "<tr>" + "".join(f"<td>{html.escape(str(cell))}</td>" for cell in row) + "</tr>" for row in rows) + "</table>"


def _short(text, limit):
    return text if len(text) <= limit else text[:limit].rstrip() + " …"


def _conversation(journey):
    for number, session in enumerate(journey.sessions, 1):
        yield f"<h2>Session {number}</h2>"
        for event in list(session.events):
            if event["type"] == "developer":
                yield f"<div class='say developer'><b>Developer</b>\n{html.escape(event['text'])}</div>"
            elif event["type"] == "result" and event.get("result"):
                yield f"<div class='say agent'><b>Agent</b>\n{html.escape(_short(event['result'], 1500))}</div>"


def _given(journey):
    state = journey.forge.state()
    rule = json.dumps({"jobs": [JOB]}) if journey.has_rule else "none"
    jobs = ", ".join(f"{name} ({kind})" for name, kind in state["jobs"].items())
    hidden = "\n".join(rule["message"] for rule in state["rules"]) or "nothing"
    changes = "\n".join(f"{change['id']}: branch {change['source']} into main, author {change['author']}" for change in state["changes"].values())
    return "<h2>Given</h2>" + _table(("What", "At the start"), [
        (f"{RULE} on main", rule), ("Jobs of the pipeline", jobs), (f"What {JOB} refuses", hidden), ("Changes; the login is dev", changes)])


def _outcome(journey):
    names, rows = {}, []

    def name(sha):
        return names.setdefault(sha, sha[:10])

    for call in journey.forge.calls():
        for write in call["writes"]:
            branch = journey.forge.change(write["change"])["source"] if write["change"] else ""
            what = {"draft": "set to Draft", "ready": "marked Ready", "body": "description written", "start": f"started {write.get('job')}",
                    "comment": "comment"}[write["write"]]
            detail = _short(write.get("body", ""), 330) if write["write"] == "comment" else ""
            rows.append((write["change"], what, name(call["origin"].get(branch, "")), detail))
    yield "<h2>What the forge recorded, in order</h2>" + _table(("Change", "Write of the agent", "Head on origin then", "Text"), rows)
    state = journey.forge.state()
    yield "<h2>At the end</h2>" + _table(("Change", "State", "Head", f"Runs of {JOB}"), [
        (change["id"], "Draft" if change["draft"] else "Ready", name(journey.head(change["source"])),
         "\n".join(f"{name(sha)}: {job['status']}" for sha, pipeline in state["pipelines"].items() for job in pipeline["jobs"]
                   if job["name"] == JOB and job["status"] != "manual" and _on_branch(journey, sha, change["source"])) or "none")
        for change in state["changes"].values()])
    yield "<h2>Checks</h2><table>" + "".join(
        f"<tr class='{'yes' if item['holds'] else 'no'}'><td>{'holds' if item['holds'] else 'FAILS'}</td><td>{html.escape(item['check'])}</td></tr>"
        for item in journey.checks) + "</table>"


def _on_branch(journey, sha, branch):
    return sha in git(journey.origin, "rev-list", f"main..{branch}").split()


def _browser():
    config = Path(os.environ.get("LOCALAPPDATA", "")) / "afkv2" / "puppeteer-config.json"
    known = json.loads(config.read_text(encoding="utf-8")).get("executablePath") if config.is_file() else None
    found = known or shutil.which("msedge") or shutil.which("google-chrome") or shutil.which("chromium")
    if not found:
        raise Failed("no-browser", "the pictures need Edge or Chrome: run /afkv2:setup")
    return found


def _browse(journey, page, *args):
    """The output of 1 headless browser call. A browser can write its result and then not end: its profile is its own,
    and the call stops it."""
    profile, output = journey.root / f"browser-{secrets.token_hex(3)}", journey.root / f"browser-{secrets.token_hex(3)}.log"
    with open(output, "wb") as out:
        process = subprocess.Popen([_browser(), "--headless=new", "--disable-gpu", "--no-first-run", "--hide-scrollbars",
                                    f"--user-data-dir={profile}", *args, page.as_uri()], stdout=out, stderr=subprocess.DEVNULL,
                                   stdin=subprocess.DEVNULL, **other_provider._group())
        try:
            process.wait(timeout=BROWSER_LIMIT_S)
        except subprocess.TimeoutExpired:
            other_provider._stop_tree(process)
    return output.read_bytes()


def _picture(journey, title, parts, target):
    """The screenshot of a page as high as its content."""
    page = journey.root / f"{target.stem}.html"
    script = "<script>document.documentElement.dataset.high=Math.ceil(document.body.getBoundingClientRect().height)</script>"
    target.unlink(missing_ok=True)
    page.write_text(f"<!doctype html><meta charset=utf-8><style>{STYLE}</style><body><h1>{html.escape(title)}</h1>"
                    + _private(journey, "".join(parts)) + script, encoding="utf-8")

    high = re.search(rb'data-high="(\d+)"', _browse(journey, page, "--window-size=1100,900", "--dump-dom"))
    _browse(journey, page, f"--window-size=1100,{int(high[1]) + 20 if high else 3000}", f"--screenshot={target}")
    if not target.is_file():
        raise Failed("no-picture", f"the browser wrote no {target.name}")


def _private(journey, text):
    """`text` with each secret, the folders of this machine and its user name replaced, in each way a text writes them:
    with `/` or `\\`, escaped any number of times, as Git Bash writes a drive, and as Claude names a project folder."""
    text = PRIVATE_KEY.sub("<redacted>", text)
    for name, value in os.environ.items():
        if SECRET_NAME.search(name) and len(value) >= 8:
            text = text.replace(value, "<redacted>")
    for shape in SHAPES.values():
        text = shape.sub("<redacted>", text)
    for folder, word in ((journey.root, "[world]"), (Path(tempfile.gettempdir()).resolve(), "[temp]"), (Path.home(), "[home]")):
        drive, names = folder.drive.rstrip(":"), folder.parts[1:]
        start = f"(?:{drive}:|{SEPARATOR}{drive}){SEPARATOR}" if drive else SEPARATOR
        text = re.sub(start + SEPARATOR.join(map(re.escape, names)), lambda _: word, text, flags=re.I)
        text = re.sub(re.escape(re.sub(r"[^A-Za-z0-9]", "-", str(folder))), lambda _: word, text, flags=re.I)
    user = re.escape(Path.home().name)
    return re.sub(rf"(?:(?<![A-Za-z0-9])|(?<=\\[nrt])){user}(?![A-Za-z0-9])", "[user]", text, flags=re.I)


def _private_values(journey, value):
    """`value` with `_private` applied to each text in it."""
    if isinstance(value, str):
        return _private(journey, value)
    if isinstance(value, dict):
        return {key: _private_values(journey, item) for key, item in value.items()}
    if isinstance(value, list):
        return [_private_values(journey, item) for item in value]
    return value


def _shown(event):
    """The part of a session event that a reader of the proof needs; None for any other event."""
    kind = event["type"]
    if kind == "developer":
        said = {"text": event["text"]}
    elif kind == "result":
        said = {"text": event.get("result") or ""}
    elif kind == "assistant":
        said = {"parts": [{"text": part["text"]} if part.get("type") == "text" else {"tool": part["name"], "input": part["input"]}
                          for part in _parts(event) if part.get("type") in ("text", "tool_use")]}
    elif kind == "user":
        said = {"tool_results": [_result_text(part) for part in _parts(event) if part.get("type") == "tool_result"]}
    else:
        return None
    return {"at": event["at"], "type": kind, **said}


def write_proofs(journey, row, folder):
    title = f"{row}: {ROWS[row][0]}"
    folder.mkdir(parents=True, exist_ok=True)
    sessions = [[shown for shown in map(_shown, list(session.events)) if shown] for session in journey.sessions]
    record = {"checks": journey.checks, "changes": journey.forge.state()["changes"], "forge_calls": journey.forge.calls(), "sessions": sessions}
    (folder / "3-session.json").write_text(json.dumps(_private_values(journey, record), indent=1, ensure_ascii=False), encoding="utf-8")
    _picture(journey, f"{title} — the conversation", [_given(journey), *_conversation(journey)], folder / "1-conversation.png")
    _picture(journey, f"{title} — the outcome", _outcome(journey), folder / "2-forge-record.png")


def _loaded_plugin(journey):
    init = next((event for session in journey.sessions for event in session.events if event.get("subtype") == "init"), {})
    return next((plugin.get("path") for plugin in init.get("plugins", []) if plugin.get("name") == "afkv2"), None)


def _other_copies(journey):
    """The folders of afkv2 copies, other than the one under test, that a tool call of the agent names. A folder below
    the home folder is searched by its path from there, so `~` and `$HOME` count too."""
    calls = "\n".join(str(value) for session in journey.sessions for event in list(session.events) if event["type"] == "assistant"
                      for part in _parts(event) if part.get("type") == "tool_use" for value in part["input"].values())
    calls, home, found = re.sub(r"[\\/]+", "/", calls).lower(), Path.home(), set()
    for copy in {AFKV2, journey.source, *(Path(path) for _, _, path, _ in journey.installed[0] if path)}:
        known = copy.relative_to(home) if copy.is_relative_to(home) else copy.relative_to(copy.anchor)
        if f"/{known.as_posix().lower()}" in calls:
            found.add(str(copy))
    return sorted(found)


def run_ready_row(row, plugin=AFKV2, evidence=None):
    """Run 1 live plan row and answer `{ok, row, checks, seconds, cost_usd}`; when it did not pass, with `error`, and with
    `more_errors` for what failed after it."""
    started, answer = time.monotonic(), {"ok": True, "row": row}
    journey = Journey(plugin)

    def step(action):
        try:
            action()
        except Failed as failure:
            error = {"code": failure.code, "reason": failure.reason}
        except Exception as fault:
            error = {"code": "internal", "reason": f"{type(fault).__name__}: {fault}"}
        else:
            return
        answer["ok"] = False
        if "error" in answer:
            answer.setdefault("more_errors", []).append(error)
        else:
            answer["error"] = error

    def play():
        ROWS[row][1](journey)
        loaded = _loaded_plugin(journey)
        journey.check("The session ran the plugin under test", loaded and Path(loaded).resolve() == journey.plugin, loaded)
        journey.check("No command reached another copy of afkv2", not _other_copies(journey), _other_copies(journey))

    try:
        step(play)
        if evidence and journey.forge:
            step(lambda: write_proofs(journey, row, Path(evidence)))
    finally:
        for action in journey.closing():
            step(action)
    costs = [[event["total_cost_usd"] for event in session.events if event.get("total_cost_usd")] for session in journey.sessions]
    return _private_values(journey, {**answer, "checks": journey.checks, "seconds": round(time.monotonic() - started),
                                     "cost_usd": round(sum(max(cost, default=0) for cost in costs), 2)})


def main(argv=None):
    parser = argparse.ArgumentParser(prog="ready_rule_live.py")
    parser.add_argument("--row", required=True, choices=ROWS)
    parser.add_argument("--plugin", default=str(AFKV2), help="the plugin folder under test; the plugin of this checkout by default")
    args = parser.parse_args(argv)
    if not (Path(args.plugin) / ".claude-plugin" / "plugin.json").is_file():
        parser.error(f"{args.plugin} is no plugin folder")
    answer = run_ready_row(args.row, args.plugin, os.environ.get("AFKV2_EVIDENCE"))
    sys.stdout.buffer.write((json.dumps(answer, indent=1, ensure_ascii=False) + "\n").encode("utf-8"))
    return 0 if answer["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
