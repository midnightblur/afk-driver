"""The reader of the Ready rule, against a real git repository and its remote."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

AFKV2 = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(AFKV2 / "skills" / "create-change-request" / "scripts"))

import ci_watch  # noqa: E402

RULE = ".afkv2/ready.json"
SAME_REPOSITORY = {"id": "7", "cross_fork": False}


def git(cwd, *args):
    done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def commit(cwd, name, text):
    path = Path(cwd) / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(text, encoding="utf-8")
    git(cwd, "add", name)
    git(cwd, "-c", "user.name=t", "-c", "user.email=t@t.test", "-c", "commit.gpgsign=false", "commit", "-qm", "change")


def names(*jobs):
    return json.dumps({"jobs": list(jobs)})


class World:
    """A clone on branch `feat/x`, its bare remote, and a second clone that pushes what the first has not fetched."""

    def __init__(self, folder, default="main"):
        self.default, self.remote, self.work, self.other = default, folder / "remote.git", folder / "work", folder / "other"
        git(folder, "init", "-q", "--bare", "-b", default, str(self.remote))
        git(folder, "init", "-q", "-b", default, str(self.other))
        git(self.other, "remote", "add", "origin", str(self.remote))
        commit(self.other, "a.txt", "one\n")
        git(self.other, "push", "-q", "origin", default)
        git(folder, "clone", "-q", str(self.remote), str(self.work))
        git(self.work, "switch", "-qc", "feat/x")

    def push_rule(self, text):
        commit(self.other, RULE, text)
        git(self.other, "push", "-q", "origin", self.default)


@pytest.fixture(scope="module")
def proof():
    """What each read answered, kept as the proof of the run."""
    reads = []
    yield reads
    folder = os.environ.get("AFKV2_EVIDENCE")
    if folder and reads:
        Path(folder, "1-rule-reads.json").write_text(json.dumps(reads, indent=1), encoding="utf-8")


@pytest.fixture
def read(proof, request):
    def call(view=SAME_REPOSITORY):
        try:
            answer = {"jobs": ci_watch.read_ready_rule(view)}
        except ci_watch.Refusal as refusal:
            answer = {"refused": refusal.code, "reason": refusal.reason}
        proof.append({"case": request.node.name, **answer})
        return answer
    return call


@pytest.fixture
def world(tmp_path, monkeypatch):
    made = World(tmp_path)
    monkeypatch.chdir(made.work)
    return made


def test_a_rule_pushed_after_the_last_local_fetch_is_read(world, read):
    world.push_rule(names("full-build", "Lint / docs"))
    assert read() == {"jobs": ["full-build", "Lint / docs"]}
    world.push_rule(names("other"))
    assert read() == {"jobs": ["other"]}


def test_no_rule_file_names_no_job(world, read):
    assert read() == {"jobs": []}


def test_a_rule_only_on_the_branch_of_the_change_is_no_rule(world, read):
    commit(world.work, RULE, names("lint"))
    git(world.work, "push", "-q", "origin", "feat/x")
    assert read() == {"jobs": []}


def test_the_default_branch_wins_over_the_copy_on_the_branch(world, read):
    commit(world.work, RULE, names("lint"))
    world.push_rule(names("full-build"))
    assert read() == {"jobs": ["full-build"]}


def test_a_default_branch_of_another_name_is_read(tmp_path, monkeypatch, read):
    trunk = World(tmp_path, default="trunk")
    monkeypatch.chdir(trunk.work)
    trunk.push_rule(names("full-build"))
    assert read() == {"jobs": ["full-build"]}


def test_a_subfolder_reads_the_same_rule(world, monkeypatch, read):
    world.push_rule(names("full-build"))
    (world.work / "sub").mkdir()
    monkeypatch.chdir(world.work / "sub")
    assert read() == {"jobs": ["full-build"]}


@pytest.mark.parametrize("text", [
    "jobs: [full-build]", '["full-build"]', '{"jobs": ["full-build"], "commands": ["make"]}', "{}", '{"jobs": []}',
    '{"jobs": "full-build"}', '{"jobs": ["full-build", " "]}', '{"jobs": ["full-build", 7]}',
], ids=["not-json", "not-an-object", "another-field", "no-jobs", "empty", "not-a-list", "blank-name", "not-a-string"])
def test_a_rule_of_another_shape_is_broken(world, read, text):
    world.push_rule(text)
    answer = read()
    assert answer["refused"] == "rule-broken" and RULE in answer["reason"]


def test_a_folder_in_the_place_of_the_rule_is_broken(world, read):
    (world.other / ".afkv2").mkdir()
    commit(world.other, f"{RULE}/a.txt", "one\n")
    git(world.other, "push", "-q", "origin", "main")
    assert read()["refused"] == "rule-broken"


def test_a_dead_remote_is_unreadable_and_never_no_rule(world, read):
    git(world.work, "remote", "set-url", "origin", str(world.work / "no-such-remote"))
    answer = read()
    assert answer["refused"] == "rule-unreadable" and "no-such-remote" in answer["reason"]


def test_a_remote_with_no_default_branch_is_unreadable(world, read):
    git(world.remote, "symbolic-ref", "HEAD", "refs/heads/gone")
    assert read()["refused"] == "rule-unreadable"


@pytest.mark.parametrize("step", ["fetch", "ls-tree", "cat-file"])
def test_a_git_step_that_fails_is_unreadable(world, read, monkeypatch, step):
    world.push_rule(names("full-build"))
    real_run = ci_watch.shell.run_tool

    def slow(tool, args, **options):
        if args[0] == step:
            raise ci_watch.Refusal("timeout", f"`git {step}` ran past 60 s")
        return real_run(tool, args, **options)
    monkeypatch.setattr(ci_watch.shell, "run_tool", slow)
    answer = read()
    assert answer["refused"] == "rule-unreadable" and "60 s" in answer["reason"]


def test_a_change_from_a_fork_is_unreadable(world, read):
    assert read({**SAME_REPOSITORY, "cross_fork": True})["refused"] == "rule-unreadable"


def test_a_fetch_between_the_fetch_and_the_read_changes_nothing(world, read, monkeypatch):
    world.push_rule(names("full-build"))
    commit(world.work, RULE, names("lint"))
    git(world.work, "push", "-q", "origin", "feat/x")
    real_run, parallel = ci_watch.shell.run_tool, []

    def run_then_fetch(tool, args, **options):
        done = real_run(tool, args, **options)
        if args[0] == "fetch":
            git(world.work, "fetch", "-q", "origin", "feat/x")
            parallel.append(git(world.work, "show", f"FETCH_HEAD:{RULE}"))
        return done
    monkeypatch.setattr(ci_watch.shell, "run_tool", run_then_fetch)
    assert read() == {"jobs": ["full-build"]}
    assert parallel == [names("lint")]


def test_a_read_leaves_no_ref_and_moves_no_ref(world, read):
    world.push_rule(names("full-build"))
    before = git(world.work, "for-each-ref")
    read()
    assert git(world.work, "for-each-ref") == before
