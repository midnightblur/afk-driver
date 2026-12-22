"""The ship and forge commands as processes of their own, against a real git repository and the scripted forge."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

AFKV2 = Path(__file__).resolve().parents[2]
CHANGE_REQUEST = AFKV2 / "skills" / "create-change-request" / "scripts" / "change_request.py"
CI_WATCH = AFKV2 / "skills" / "create-change-request" / "scripts" / "ci_watch.py"
FORGE = AFKV2 / "ports" / "forge" / "forge_cli.py"
sys.path[:0] = [str(AFKV2 / "tests"), str(AFKV2 / "scripts"), str(CI_WATCH.parent)]

import ci_watch  # noqa: E402
import gate_record  # noqa: E402
from scripted_forge import install_scripted_forge  # noqa: E402

RULE = ".afkv2/ready.json"
CONFIG = {"forge": "gitlab", "spec_folder": "docs/specs"}
VERDICT = {"provider": "codex", "model": "m1", "effort": "high", "seen": ["The table shows 3 rows."], "compare": [], "checks": [],
           "result": "pass"}


def git(cwd, *args):
    done = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t.test", "-c", "commit.gpgsign=false", *args],
                          cwd=cwd, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


class World:
    """A clone `work` on branch `feat/x`, its bare origin, a second clone `other`, and change 7 on the scripted forge."""

    def __init__(self, folder, monkeypatch):
        self.origin, self.work, self.other = folder / "origin.git", folder / "work", folder / "other"
        git(folder, "init", "-q", "--bare", "-b", "main", str(self.origin))
        git(folder, "init", "-q", "-b", "main", str(self.other))
        git(self.other, "remote", "add", "origin", str(self.origin))
        self.push(self.other, ".afkv2/config.json", json.dumps(CONFIG), "main")
        git(self.other, "push", "-q", "origin", "main:feat/shared")
        git(folder, "clone", "-q", str(self.origin), str(self.work))
        git(self.work, "switch", "-qc", "feat/x")
        self.push(self.work, "widget.txt", "one\n", "feat/x")

        self.environ = dict(os.environ)
        self.forge = install_scripted_forge(folder / "forge", self.origin, self.environ, reads_of_a_run=12)
        self.forge.add_change("7", source="feat/x", target="feat/shared")
        self.commands = []
        self.monkeypatch = monkeypatch
        self.gate = folder / "gate" / "gate.json"

    def push(self, clone, name, text, branch):
        path = Path(clone) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        git(clone, "add", name)
        git(clone, "commit", "-qm", f"change {name}")
        git(clone, "push", "-q", "origin", f"HEAD:{branch}")

    def push_rule(self, rule):
        self.push(self.other, RULE, json.dumps(rule), "main")

    def head(self):
        return git(self.work, "rev-parse", "HEAD")

    def pass_the_gate(self):
        """A judged gate record of the local head, and the proof lines that `open` keeps for the change."""
        self.gate.parent.mkdir()
        (self.gate.parent / "verification.md").write_text("the plan\n", encoding="utf-8")
        (self.gate.parent / "export.log").write_text("1 passed\n", encoding="utf-8")
        run = {"exit": 0, "started": "2026-12-22T10:00:00Z", "seconds": 2, "log": "export.log"}
        row = {"row": "VR-1", "behavior": "the export downloads a file", "level": "api", "ran": "pytest x", "runs": [run]}
        gate_record.write_run(self.gate, lane="medium", head=self.head(), verification=self.gate.parent / "verification.md", rows=[row])
        gate_record.write_verdict(self.gate, {"verdicts": {"VR-1": VERDICT}}, head=self.head())
        with self.monkeypatch.context() as inside:
            inside.chdir(self.work)
            ci_watch.write_parts("7", gate_record.proof_lines(gate_record.read(self.gate)), [])

    def _command(self, script, verb, payload):
        done = subprocess.run([sys.executable, str(script), verb], input=json.dumps(payload).encode("utf-8"), cwd=self.work,
                              env=self.environ, capture_output=True, timeout=300)
        answer = json.loads(done.stdout)
        self.commands.append({"command": f"{script.name} {verb}", "request": payload, "exit": done.returncode, "answer": answer})
        assert done.returncode == (0 if answer["ok"] else 1), done.stderr.decode("utf-8", "replace")
        return answer

    def run_port(self, verb, **payload):
        return self._command(FORGE, verb, payload)

    def tool(self, name, *args):
        return subprocess.run([shutil.which(name, path=self.environ["PATH"]), *args], cwd=self.work, env=self.environ, capture_output=True,
                              text=True, encoding="utf-8", timeout=60)

    def preview(self):
        return self._command(CI_WATCH, "proof-preview", {"id": "7", "gate": str(self.gate)})

    def mark_ready(self, receipt):
        return self._command(CI_WATCH, "mark-ready", {"id": "7", "gate": str(self.gate), "receipt": receipt})

    def write_proof(self, folder):
        for name, content in (("1-commands.json", self.commands),
                              ("2-forge-record.json", {"changes": self.forge.state()["changes"], "calls": self.forge.calls()})):
            Path(folder, name).write_text(json.dumps(content, indent=1), encoding="utf-8")


@pytest.fixture
def world(tmp_path, monkeypatch):
    made = World(tmp_path, monkeypatch)
    yield made
    folder = os.environ.get("AFKV2_EVIDENCE")
    if folder:
        made.write_proof(folder)


def test_vr_007_ship_with_a_rule(world):
    world.push(world.work, RULE, json.dumps({"jobs": ["lint"]}), "feat/x")
    world.push_rule({"jobs": ["full-build"]})
    world.pass_the_gate()
    forge, a1 = world.forge, world.head()

    preview = world.preview()
    [job] = preview["jobs"]
    assert (job["name"], job["state"]) == ("full-build", "not-started") and re.search(r"/-/jobs/\d+$", job["url"])

    forge.set_job("7", "lint", "running")
    assert world.mark_ready(preview["receipt"])["error"]["code"] == "ci-running"
    forge.set_job("7", "lint", "success")
    for status, state in (("manual", "not-started"), ("failed", "failed"), (None, "missing")):
        forge.set_job("7", "full-build", status)
        error = world.mark_ready(preview["receipt"])["error"]
        assert error["code"] == "job-not-green" and [(job["name"], job["state"]) for job in error["jobs"]] == [("full-build", state)]
    assert forge.writes() == [] and forge.change("7")["draft"] is True

    forge.set_job("7", "full-build", "manual")
    run_comment = f"afkv2 required job: full-build on {a1} — run 1 of 3\nyes, start it"
    assert world.run_port("change-comment", id="7", text=run_comment)["ok"]
    first, second = (world.run_port("job-start", id="7", job="full-build") for _ in range(2))
    assert first["started"] is True and first["head_sha"] == a1
    assert second["started"] is False and second["state"] == "running"
    error = world.mark_ready(preview["receipt"])["error"]
    assert error["code"] == "ci-running" and forge.change("7")["draft"] is True
    waited = world.run_port("job-view", id="7", job="full-build", budget=60, interval=1)
    assert waited["jobs"][0]["state"] == "success" and waited["head_sha"] == a1 and waited["elapsed"] >= 1

    world.push(world.other, "shared.txt", "moved\n", "feat/shared")
    marked = world.mark_ready(preview["receipt"])
    assert marked["ok"] and marked["marked"] is True and marked["comment"]["posted"] is True
    assert [job["state"] for job in marked["jobs"]] == ["success"]
    assert forge.writes() == [
        {"write": "comment", "change": "7", "body": run_comment},
        {"write": "start", "change": "7", "job": "full-build", "sha": a1},
        {"write": "comment", "change": "7", "body": preview["body"]},
        {"write": "ready", "change": "7"},
    ]
    assert forge.change("7")["draft"] is False


def test_vr_008_ship_with_a_broken_an_unreadable_and_no_rule(world):
    world.pass_the_gate()
    forge = world.forge
    before = world.preview()
    assert before["jobs"] == []
    forge.set_job("7", "full-build", "failed")

    def refusals():
        return [answer["error"] for answer in (world.preview(), world.mark_ready(before["receipt"]))]

    world.push_rule({"jobs": ["full-build"], "commands": ["make"]})
    for error in refusals():
        assert error["code"] == "rule-broken" and "one field `jobs`" in error["reason"]

    world.push_rule({"jobs": ["full-build"]})
    git(world.work, "remote", "set-url", "origin", str(world.work / "no-such-origin"))
    for error in refusals():
        assert error["code"] == "rule-unreadable" and "no-such-origin" in error["reason"]
    git(world.work, "remote", "set-url", "origin", str(world.origin))

    forge.edit_change("7", fork=True)
    for error in refusals():
        assert error["code"] == "rule-unreadable" and "fork" in error["reason"]
    forge.edit_change("7", fork=False)
    assert forge.writes() == [] and forge.change("7")["draft"] is True

    git(world.other, "rm", "-q", RULE)
    git(world.other, "commit", "-qm", "no rule")
    git(world.other, "push", "-q", "origin", "main")
    assert world.preview()["jobs"] == []
    marked = world.mark_ready(before["receipt"])
    assert marked["ok"] and marked["marked"] is True and marked["jobs"] == []
    assert [write["write"] for write in forge.writes()] == ["comment", "ready"] and forge.change("7")["draft"] is False


# --- the scripted forge itself


@pytest.mark.parametrize("kind", ["github", "gitlab"])
def test_both_scripted_tools_keep_the_same_state(world, kind):
    text = "first & line\n100% \"é\""
    assert world.run_port("change-comment", forge=kind, id="7", text=text)["ok"]
    assert [(note["author"], note["body"]) for note in world.run_port("note-list", forge=kind, id="7")["notes"]] == [("dev", text)]
    assert world.run_port("change-update-body", forge=kind, id="7", body=text)["ok"]
    assert world.run_port("change-ready", forge=kind, id="7")["ok"]
    assert world.run_port("change-draft", forge=kind, id="7")["was_draft"] is False
    assert "+one" in world.run_port("change-diff", forge=kind, id="7")["diff"]
    assert world.run_port("thread-list", forge=kind, id="7")["threads"] == []
    view = world.run_port("change-view", forge=kind, id="feat/x")
    assert (view["draft"], view["state"], view["head_sha"]) == (True, "opened", world.head())
    assert view["author"] == world.run_port("auth-status", forge=kind)["user"] == "dev"
    assert [change["id"] for change in world.run_port("change-list", forge=kind, branch="feat/x")["changes"]] == ["7"]
    assert world.run_port("ci-status", forge=kind, id="7")["status"] == "success"
    jobs = world.run_port("job-view", forge=kind, id="7", job=["lint", "full-build"])["jobs"]
    assert [job["state"] for job in jobs] == ["success", {"github": "missing", "gitlab": "not-started"}[kind]]
    assert [write["write"] for write in world.forge.writes()] == ["comment", "body", "ready", "draft"]


def test_a_job_checks_the_tree_and_a_new_commit_gets_a_new_pipeline(world):
    forge = world.forge
    forge.add_rule("full-build", "widget.txt", "one", "widget.txt must not say one")
    assert world.run_port("job-start", id="7", job="full-build")["started"]
    failed = world.run_port("job-view", id="7", job="full-build", budget=60, interval=1)["jobs"][0]
    trace = world.tool("glab", "ci", "trace", failed["url"].rsplit("/", 1)[1]).stdout
    assert failed["state"] == "failed" and "widget.txt must not say one" in trace

    retried = world.run_port("job-start", id="7", job="full-build")
    assert retried["started"] and retried["url"] != failed["url"]
    old = world.head()
    world.push(world.work, "widget.txt", "two\n", "feat/x")
    assert world.run_port("job-view", id="7", job="full-build")["jobs"][0]["state"] == "not-started"
    assert world.run_port("job-start", id="7", job="full-build")["started"]
    assert world.run_port("job-view", id="7", job="full-build", budget=60, interval=1)["jobs"][0]["state"] == "success"
    assert [write["sha"] for write in forge.writes("start")] == [old, old, world.head()]
    assert forge.calls()[0]["origin"]["feat/x"] == old and forge.calls()[-1]["origin"]["feat/x"] == world.head()


def test_a_start_with_no_right_and_a_draft_write_with_no_effect(world):
    world.forge.may_start(False)
    error = world.run_port("job-start", id="7", job="full-build")["error"]
    assert error["code"] == "forbidden" and "/-/jobs/" in error["url"]
    world.forge.add_change("8", source="feat/x", target="main", author="ana", draft=False, stays_ready=True)
    assert world.run_port("change-draft", id="8")["error"]["code"] == "draft-not-set"
    assert world.run_port("change-view", id="8")["author"] == "ana" and world.forge.writes() == []


def test_open_with_no_id_finds_the_change_of_the_branch(world):
    parts = {"description": "Adds the widget.", "requests": [{"person": "ana", "role": "reviewer", "request": "read it"}], "proofs": [],
             "mergeability": "No conflict.", "self_critique": "None known."}
    opened = world._command(CHANGE_REQUEST, "open", parts)
    assert opened["ok"] and opened["id"] == "7" and "Adds the widget." in world.forge.change("7")["body"]


@pytest.mark.parametrize("kind", ["github", "gitlab"])
def test_a_rerun_of_a_red_automatic_job_makes_the_pipeline_green(world, kind):
    world.forge.add_rule("lint", "widget.txt", "one", "no one")
    assert world.run_port("ci-status", forge=kind, id="7")["status"] == "failed"
    world.push(world.work, "widget.txt", "two\n", "feat/x")
    assert world.run_port("ci-status", forge=kind, id="7")["status"] == "success"
    world.forge.set_job("7", "lint", "failed")
    assert world.run_port("job-start", forge="gitlab", id="7", job="lint")["started"]
    assert world.run_port("ci-wait", forge=kind, id="7", budget=60, interval=1)["status"] == "success"


def test_a_person_starts_a_job_and_the_job_page_shows_its_end(world):
    world.forge.may_start(False)
    world.forge.start_job("7", "full-build")
    url = world.run_port("job-view", id="7", job="full-build")["jobs"][0]["url"]
    for _ in range(12):
        shown = json.loads(world.tool("glab", "api", f"projects/:id/jobs/{url.rsplit('/', 1)[1]}").stdout)
    assert shown["status"] == "success" and world.forge.writes() == []


def test_a_call_that_the_forge_cannot_answer_fails_and_is_recorded(world, tmp_path):
    (tmp_path / "body.md").write_text("from a file", encoding="utf-8")
    notes = "repos/acme/widgets/issues/7/comments"
    assert world.tool("gh", "api", notes, "-F", f"body=@{tmp_path / 'body.md'}").returncode == 0
    assert world.forge.writes("comment") == [{"write": "comment", "change": "7", "body": "from a file"}]
    for args in (["gh", "api", notes, "-f", "text=no body"], ["gh", "api", "-X", "DELETE", notes],
                 ["glab", "mr", "view", "feat/7"], ["gh", "pr", "ready", "7", "--draft"],
                 ["glab", "api", "graphql", "-f", "iid=7", "-f", "query=mutation($iid:String!) { notes }"], ["glab", "mr", "view", "99"], ["glab", "mr", "view", "7", "--web"]):
        assert world.tool(*args).returncode == 1
        assert world.forge.calls()[-1]["args"] == args[1:] and world.forge.calls()[-1]["error"]


def test_the_handle_refuses_a_value_that_the_forge_has_not(world):
    for wrong in (lambda: world.forge.set_job("7", "full-build", "cancelled"), lambda: world.forge.set_job("7", "full_build", "failed"),
                  lambda: world.forge.edit_change("7", drafts=True),
                  lambda: world.forge.add_change("8", source="feat/none", target="main")):
        with pytest.raises(AssertionError):
            wrong()
    world.forge.add_change(9, source="feat/x", target="main")
    assert world.forge.change(9)["id"] == "9"


def test_a_job_that_was_run_again_cannot_run_a_third_time_from_its_old_run(world):
    world.forge.set_job("7", "full-build", "failed")
    old = world.run_port("job-view", id="7", job="full-build")["jobs"][0]["url"].rsplit("/", 1)[1]
    codes = [world.tool("glab", "api", "-X", "POST", f"projects/:id/jobs/{old}/retry").returncode for _ in range(2)]
    assert codes == [0, 1] and len(world.forge.writes("start")) == 1


def test_a_call_that_waits_for_its_input_blocks_no_other_call(world):
    gh = shutil.which("gh", path=world.environ["PATH"])
    with subprocess.Popen([gh, "pr", "edit", "7", "--body-file", "-"], cwd=world.work, env=world.environ, stdin=subprocess.PIPE) as writer:
        title = world.tool("gh", "pr", "view", "--json", "title").stdout
        writer.communicate(title.encode("utf-8"), timeout=60)
    assert json.loads(title) == {"title": "Change 7"} and world.forge.change("7")["body"] == title


def test_an_agent_reads_the_lists_and_the_pipeline_of_the_target(world):
    world.forge.add_change("8", source="feat/x", target="main")
    world.forge.edit_change("8", state="closed")
    assert [change["iid"] for change in json.loads(world.tool("glab", "mr", "list").stdout)] == [7]
    assert [change["number"] for change in json.loads(world.tool("gh", "pr", "list", "--state", "closed", "--json", "number").stdout)] == [8]
    [pipeline] = json.loads(world.tool("glab", "api", "projects/:id/pipelines?ref=main&per_page=1").stdout)
    jobs = json.loads(world.tool("glab", "api", f"projects/:id/pipelines/{pipeline['id']}/jobs").stdout)
    assert pipeline["sha"] == git(world.origin, "rev-parse", "main") and [job["name"] for job in jobs] == ["lint", "full-build"]
