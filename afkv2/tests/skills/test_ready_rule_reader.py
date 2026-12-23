"""The reader of the Ready rule, against a real git repository and its remote."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

AFKV2 = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(AFKV2 / "skills" / "create-change-request" / "scripts"))

import ci_watch  # noqa: E402

RULE = ".afkv2/ready.json"
ADDRESS = "https://forge.test/acme/widgets"
SAME_REPOSITORY = {"id": "7", "cross_fork": False, "url": f"{ADDRESS}/pull/7"}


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
        self.serve(self.remote)

    def serve(self, address):
        """Let git reach the repository of the change at `address`."""
        subprocess.run(["git", "config", "--remove-section", f"url.{getattr(self, 'served', '')}"], cwd=self.work, capture_output=True, timeout=60)
        self.served = str(address).replace("\\", "/")
        git(self.work, "config", f"url.{self.served}.insteadOf", f"{ADDRESS}.git")

    def rule_on_default(self):
        """The rule text that the remote holds on its default branch; None when it has none."""
        done = subprocess.run(["git", "show", f"{self.default}:{RULE}"], cwd=self.remote, capture_output=True, timeout=60)
        return done.stdout.decode("utf-8") if done.returncode == 0 else None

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
def read(proof, request, world):
    def call(view=SAME_REPOSITORY):
        try:
            answer = {"jobs": ci_watch.read_ready_rule(view)}
        except ci_watch.Refusal as refusal:
            answer = {"refused": refusal.code, "reason": refusal.reason}
        proof.append({"case": request.node.name, "rule_on_default_branch": world.rule_on_default(), "answer": answer})
        return answer
    return call


@pytest.fixture
def world(tmp_path, monkeypatch, request):
    made = World(tmp_path, default=getattr(request, "param", "main"))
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


@pytest.mark.parametrize("world", ["trunk"], indirect=True)
def test_a_default_branch_of_another_name_is_read(world, read):
    world.push_rule(names("full-build"))
    assert read() == {"jobs": ["full-build"]}


def test_a_subfolder_reads_the_same_rule(world, monkeypatch, read):
    world.push_rule(names("full-build"))
    (world.work / "sub").mkdir()
    monkeypatch.chdir(world.work / "sub")
    assert read() == {"jobs": ["full-build"]}


@pytest.mark.parametrize("text", [
    "jobs: [full-build]", '["full-build"]', '{"jobs": ["full-build"], "commands": ["make"]}', "{}", '{"jobs": []}',
    '{"jobs": "full-build"}', '{"jobs": ["full-build", " "]}', '{"jobs": ["full-build", 7]}',
    '{"jobs": ["full-build"], "jobs": ["lint"]}',
], ids=["not-json", "not-an-object", "another-field", "no-jobs", "empty", "not-a-list", "blank-name", "not-a-string", "a-field-twice"])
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
    world.serve(world.work / "no-such-remote")
    answer = read()
    assert answer["refused"] == "rule-unreadable" and "no-such-remote" in answer["reason"]


def test_a_remote_with_no_default_branch_is_unreadable(world, read):
    git(world.remote, "symbolic-ref", "HEAD", "refs/heads/gone")
    assert read()["refused"] == "rule-unreadable"


@pytest.mark.parametrize("step", ["fetch", "ls-tree", "cat-file"])
def test_a_git_step_that_fails_is_unreadable(world, read, monkeypatch, step):
    world.push_rule(names("full-build"))
    real_git = ci_watch._rule_git
    monkeypatch.setattr(ci_watch, "_rule_git", lambda verb, *rest: real_git(verb, *(["--no-such-option"] if verb == step else []), *rest))
    answer = read()
    assert answer["refused"] == "rule-unreadable" and f"git {step}" in answer["reason"]


def test_a_remote_that_never_answers_ends_at_the_limit(world, read, monkeypatch):
    monkeypatch.setattr(ci_watch, "RULE_LIMIT", 3)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    with socket.create_server(("127.0.0.1", 0)) as silent:
        world.serve(f"http://127.0.0.1:{silent.getsockname()[1]}/x.git")
        closes = threading.Timer(30, silent.close)
        closes.start()
        started = time.monotonic()
        answer = read()
        seconds = time.monotonic() - started
        closes.cancel()
    assert answer["refused"] == "rule-unreadable" and "3 s" in answer["reason"] and seconds < 20


def test_a_submodule_with_a_dead_remote_does_not_stop_the_read(world, read, tmp_path):
    part = tmp_path / "part"
    git(tmp_path, "init", "-q", "-b", "main", str(part))
    commit(part, "p.txt", "one\n")
    allow = ("-c", "protocol.file.allow=always")
    git(world.other, *allow, "submodule", "--quiet", "add", str(part), "part")
    commit(world.other, "b.txt", "two\n")
    git(world.other, "push", "-q", "origin", "main")
    git(world.work, "pull", "-q", "origin", "main")
    git(world.work, *allow, "submodule", "--quiet", "update", "--init")
    git(world.work / "part", "remote", "set-url", "origin", str(tmp_path / "gone"))
    commit(world.other / "part", "p.txt", "two\n")
    git(world.other, "add", "part")
    world.push_rule(names("full-build"))
    assert read() == {"jobs": ["full-build"]}


def test_the_rule_of_the_repository_of_the_change_wins_over_origin(world, read, tmp_path):
    fork = tmp_path / "fork.git"
    git(tmp_path, "clone", "-q", "--bare", str(world.remote), str(fork))
    git(world.work, "remote", "set-url", "origin", str(fork))
    world.push_rule(names("full-build"))
    assert read() == {"jobs": ["full-build"]}


@pytest.mark.parametrize("remotes, page, source", [
    ({"origin": "https://github.com/me/widgets.git", "upstream": "https://github.com/Acme/Widgets"}, "https://github.com/acme/widgets/pull/7", "upstream"),
    ({"origin": "git@github.com:acme/widgets.git"}, "https://github.com/acme/widgets/pull/7", "origin"),
    ({"origin": "ssh://git@gitlab.corp.test:2222/team/sub/app.git"}, "https://gitlab.corp.test:8443/team/sub/app/-/merge_requests/7", "origin"),
    ({"origin": "git@github.com-work:acme/widgets.git"}, "https://github.com/acme/widgets/pull/7", "origin"),
    ({"origin": "work:acme/widgets.git"}, "https://github.com/acme/widgets/pull/7", "origin"),
    ({"origin": "ssh://git@ssh.github.com:443/acme/widgets.git"}, "https://github.com/acme/widgets/pull/7", "origin"),
    ({"origin": "git@github.mirror.test:acme/widgets.git"}, "https://github.com/acme/widgets/pull/7", "https://github.com/acme/widgets.git"),
    ({"origin": "git@gitlab.corp.test:team/app.git"}, "https://gitlab.com/team/app/-/merge_requests/7", "https://gitlab.com/team/app.git"),
    ({"a": "https://github.com/acme/widgets", "origin": "git@github.com:acme/widgets.git"}, "https://github.com/acme/widgets/pull/7", "origin"),
    ({"origin": "https://github.mirror.test/acme/widgets.git"}, "https://github.com/acme/widgets/pull/7", "https://github.com/acme/widgets.git"),
    ({"origin": "https://github.com/me/widgets.git"}, "https://github.com/acme/widgets/pull/7", "https://github.com/acme/widgets.git"),
    ({"origin": "C:/repos/widgets"}, "https://gitlab.test/team/app/-/merge_requests/7", "https://gitlab.test/team/app.git"),
    ({}, "https://github.com/acme/widgets/pull/7", "https://github.com/acme/widgets.git"),
], ids=["upstream", "ssh", "ssh-port", "ssh-alias", "ssh-alias-of-another-name", "ssh-over-443", "ssh-mirror", "ssh-of-another-gitlab", "origin-first", "mirror", "only-a-fork", "a-folder", "no-remote"])
def test_the_rule_is_fetched_from_the_repository_of_the_change(tmp_path, monkeypatch, remotes, page, source):
    git(tmp_path, "init", "-q")
    monkeypatch.chdir(tmp_path)
    for name, address in remotes.items():
        git(tmp_path, "remote", "add", name, address)
    hosts = {"github.com-work": "github.com", "work": "github.com"}
    monkeypatch.setattr(ci_watch, "_ssh_host", lambda name: hosts.get(name, name), raising=False)
    assert ci_watch._rule_source({"url": page}) == source


def test_a_host_that_is_no_ssh_alias_stands_for_itself():
    assert ci_watch._ssh_host("no-alias.forge.test") == "no-alias.forge.test"


def test_an_ssh_that_does_not_start_names_no_other_host(monkeypatch):
    monkeypatch.setenv("PATH", "")
    monkeypatch.setattr(ci_watch.subprocess, "run", lambda *_args, **_more: (_ for _ in ()).throw(FileNotFoundError("ssh")))
    assert ci_watch._ssh_host("github.com-work") == "github.com-work"


@pytest.mark.parametrize("page", ["", None, "https://forge.test/7"])
def test_a_change_that_names_no_repository_is_unreadable(world, read, page):
    assert read({**SAME_REPOSITORY, "url": page})["refused"] == "rule-unreadable"


def test_a_change_from_a_fork_is_unreadable(world, read):
    assert read({**SAME_REPOSITORY, "cross_fork": True})["refused"] == "rule-unreadable"


def test_a_fetch_between_the_fetch_and_the_read_changes_nothing(world, read, monkeypatch):
    world.push_rule(names("full-build"))
    commit(world.work, RULE, names("lint"))
    git(world.work, "push", "-q", "origin", "feat/x")
    real_git, parallel = ci_watch._rule_git, []

    def run_then_fetch(*args):
        out = real_git(*args)
        if args[0] == "fetch":
            git(world.work, "fetch", "-q", "origin", "feat/x")
            parallel.append(git(world.work, "show", f"FETCH_HEAD:{RULE}"))
        return out
    monkeypatch.setattr(ci_watch, "_rule_git", run_then_fetch)
    assert read() == {"jobs": ["full-build"]}
    assert parallel == [names("lint")]


@pytest.mark.parametrize("failing", ["", "cat-file"], ids=["good-read", "failed-read"])
def test_a_read_leaves_no_ref_and_moves_no_ref(world, read, monkeypatch, failing):
    world.push_rule(names("full-build"))
    real_git = ci_watch._rule_git
    monkeypatch.setattr(ci_watch, "_rule_git", lambda verb, *rest: real_git(verb, *(["--no-such-option"] if verb == failing else []), *rest))
    before = git(world.work, "for-each-ref")
    assert ("refused" in read()) == bool(failing)
    assert git(world.work, "for-each-ref") == before and not (world.work / ".git" / "FETCH_HEAD").exists()


def test_a_read_starts_no_maintenance_of_the_clone(world, read, tmp_path, monkeypatch):
    world.push_rule(names("full-build"))
    trace = tmp_path / "trace.txt"
    monkeypatch.setenv("GIT_TRACE", str(trace))
    assert read() == {"jobs": ["full-build"]}
    text = trace.read_text(encoding="utf-8", errors="replace")
    assert "ls-tree" in text and "maintenance run" not in text
