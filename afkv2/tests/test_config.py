import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import afkv2_config  # noqa: E402

READER = SCRIPTS / "afkv2_config.py"


def make_repo(tmp_path, config):
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    if config is not None:
        (repo / ".afkv2").mkdir()
        body = config if isinstance(config, str) else json.dumps(config)
        (repo / ".afkv2" / "config.json").write_text(body, encoding="utf-8")
    return repo


@pytest.fixture(autouse=True)
def local_app_data(tmp_path, monkeypatch):
    folder = tmp_path / "localappdata"
    monkeypatch.setenv("LOCALAPPDATA", str(folder))
    return folder


FULL = {
    "spec_folder": "docs/specs",
    "tracker": {"kind": "jira", "project": "ABC"},
    "ownership": {"own": ["src/**"], "shared": ["lib/**"]},
    "forge": "github",
}


def test_resolves_spec_folder_tracker_ownership_and_data_folder(tmp_path, local_app_data):
    repo = make_repo(tmp_path, FULL)
    answer = afkv2_config.read_config(repo)
    assert answer == {
        "ok": True,
        "repo_root": str(repo),
        "config_file": str(repo / ".afkv2" / "config.json"),
        "spec_folder": str(repo / "docs" / "specs"),
        "tracker": {"kind": "jira", "project": "ABC"},
        "ownership": {"own": ["src/**"], "shared": ["lib/**"]},
        "forge": "github",
        "data_folder": str(local_app_data / "afkv2"),
        "frontends": [],
    }


def test_finds_the_config_from_a_subfolder(tmp_path):
    repo = make_repo(tmp_path, FULL)
    deep = repo / "a" / "b"
    deep.mkdir(parents=True)
    assert afkv2_config.read_config(deep)["repo_root"] == str(repo)


def test_stops_at_the_repository_root(tmp_path):
    outer = make_repo(tmp_path, FULL)
    inner = outer / "nested"
    (inner / ".git").mkdir(parents=True)
    answer = afkv2_config.read_config(inner)
    assert answer["ok"] is False
    assert answer["error"]["code"] == "no-config"


def test_missing_ownership_and_tracker_answer_null(tmp_path):
    repo = make_repo(tmp_path, {"spec_folder": "docs"})
    answer = afkv2_config.read_config(repo)
    assert answer["ok"] is True
    assert answer["ownership"] is None
    assert answer["tracker"] is None


@pytest.mark.parametrize("forge", ["github", "gitlab"])
def test_answers_the_forge_key(tmp_path, forge):
    repo = make_repo(tmp_path, {"spec_folder": "docs", "forge": forge})
    assert afkv2_config.read_config(repo)["forge"] == forge


@pytest.mark.parametrize("config", [{"spec_folder": "docs"}, {"spec_folder": "docs", "forge": None}])
def test_forge_answers_null_when_the_key_is_absent_or_null(tmp_path, config):
    answer = afkv2_config.read_config(make_repo(tmp_path, config))
    assert answer["ok"] is True
    assert answer["forge"] is None


def test_forge_does_not_replace_the_required_spec_folder(tmp_path):
    answer = afkv2_config.read_config(make_repo(tmp_path, {"forge": "github"}))
    assert answer["ok"] is False
    assert answer["error"]["code"] == "bad-value"
    assert "spec_folder" in answer["error"]["reason"]


@pytest.mark.parametrize(
    "config, field",
    [
        ({}, "spec_folder"),
        ({"spec_folder": ""}, "spec_folder"),
        ({"spec_folder": 3}, "spec_folder"),
        ({"spec_folder": "../outside"}, "spec_folder"),
        ({"spec_folder": "/abs"}, "spec_folder"),
        pytest.param(
            {"spec_folder": "C:/abs"},
            "spec_folder",
            marks=pytest.mark.skipif(sys.platform != "win32", reason="a drive letter is absolute only on Windows"),
        ),
        ({"spec_folder": "docs", "tracker": {"kind": "trello"}}, "tracker.kind"),
        ({"spec_folder": "docs", "tracker": "jira"}, "tracker"),
        ({"spec_folder": "docs", "ownership": {"mine": ["x"]}}, "ownership.mine"),
        ({"spec_folder": "docs", "ownership": {"own": "src/**"}}, "ownership.own"),
        ({"spec_folder": "docs", "ownership": {"own": [""]}}, "ownership.own"),
        ([], "config"),
        ({"spec_folder": "docs", "forge": "bitbucket"}, "forge"),
        ({"spec_folder": "docs", "forge": "GitHub"}, "forge"),
        ({"spec_folder": "docs", "forge": ""}, "forge"),
        ({"spec_folder": "docs", "forge": 3}, "forge"),
        ({"spec_folder": "docs", "forge": False}, "forge"),
        ({"spec_folder": "docs", "forge": ["github"]}, "forge"),
        ({"spec_folder": "docs", "forge": {"kind": "github"}}, "forge"),
    ],
)
def test_bad_values_are_refused_and_named(tmp_path, config, field):
    repo = make_repo(tmp_path, config)
    answer = afkv2_config.read_config(repo)
    assert answer["ok"] is False
    assert answer["error"]["code"] == "bad-value"
    assert field in answer["error"]["reason"]


def test_unparseable_config_is_unreadable(tmp_path):
    repo = make_repo(tmp_path, "{not json")
    answer = afkv2_config.read_config(repo)
    assert answer["error"]["code"] == "unreadable"


def test_missing_local_app_data_is_unreadable(tmp_path, monkeypatch):
    repo = make_repo(tmp_path, FULL)
    monkeypatch.delenv("LOCALAPPDATA")
    answer = afkv2_config.read_config(repo)
    assert answer["error"]["code"] == "no-data-folder"


def run_reader(*args, cwd):
    done = subprocess.run(
        [sys.executable, str(READER), *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
    )
    return done.returncode, json.loads(done.stdout)


def test_read_command_answers_one_json_object_exit_0(tmp_path):
    repo = make_repo(tmp_path, FULL)
    code, answer = run_reader("read", cwd=repo)
    assert code == 0
    assert answer["ok"] is True
    assert answer["spec_folder"] == str(repo / "docs" / "specs")


def test_read_command_exit_1_on_refusal(tmp_path):
    repo = make_repo(tmp_path, {"spec_folder": "../x"})
    code, answer = run_reader("read", cwd=repo)
    assert code == 1
    assert answer == {"ok": False, "error": {"code": "bad-value", "reason": answer["error"]["reason"]}}


def test_read_command_answers_forge_and_exits_1_on_a_bad_forge(tmp_path):
    code, answer = run_reader("read", cwd=make_repo(tmp_path, FULL))
    assert code == 0
    assert answer["forge"] == "github"
    bad = make_repo(tmp_path / "bad", {"spec_folder": "docs", "forge": "bitbucket"})
    code, answer = run_reader("read", cwd=bad)
    assert code == 1
    assert answer["error"]["code"] == "bad-value"


def test_read_command_exit_1_with_no_config(tmp_path):
    repo = make_repo(tmp_path, None)
    code, answer = run_reader("read", cwd=repo)
    assert code == 1
    assert answer["error"]["code"] == "no-config"


def test_read_command_exit_2_on_unreadable_input(tmp_path):
    repo = make_repo(tmp_path, "{not json")
    code, answer = run_reader("read", cwd=repo)
    assert code == 2
    assert answer["error"]["code"] == "unreadable"


def test_read_command_takes_a_start_folder(tmp_path):
    repo = make_repo(tmp_path, FULL)
    code, answer = run_reader("read", "--start", str(repo), cwd=tmp_path)
    assert code == 0
    assert answer["repo_root"] == str(repo)


@pytest.mark.parametrize("args", [("write",), ("--help",), ("read", "-h"), ()])
def test_every_usage_error_answers_json_with_exit_2(tmp_path, args):
    code, answer = run_reader(*args, cwd=tmp_path)
    assert code == 2
    assert answer["ok"] is False
    assert set(answer["error"]) == {"code", "reason"}
    assert answer["error"]["code"] == "usage"
    assert isinstance(answer["error"]["reason"], str) and answer["error"]["reason"]


LIVE = {
    "start": "python -m http.server 4387",
    "address": "http://127.0.0.1:4387",
    "ready_seconds": 30,
    "stop": None,
    "needs": ["API_TOKEN"],
    "proven_at": "2026-11-11",
    "proven_head": "a" * 40,
}


def test_live_block_is_left_out_when_absent(tmp_path):
    answer = afkv2_config.read_config(make_repo(tmp_path, FULL))
    assert answer["ok"] is True
    assert "live" not in answer


def test_live_block_is_returned_when_present(tmp_path):
    answer = afkv2_config.read_config(make_repo(tmp_path, {**FULL, "live": LIVE}))
    assert answer["ok"] is True
    assert answer["live"] == LIVE


def test_live_block_gets_its_defaults(tmp_path):
    block = {"start": "serve", "address": "https://localhost:8443/app"}
    answer = afkv2_config.read_config(make_repo(tmp_path, {**FULL, "live": block}))
    assert answer["live"] == {**block, "ready_seconds": 120, "stop": None, "needs": [], "proven_at": None, "proven_head": None}


@pytest.mark.parametrize(
    "block, field",
    [
        ("serve", "live"),
        ({"address": "http://x"}, "live.start"),
        ({"start": "", "address": "http://x"}, "live.start"),
        ({"start": "serve"}, "live.address"),
        ({"start": "serve", "address": "ftp://x"}, "live.address"),
        ({"start": "serve", "address": "http://"}, "live.address"),
        ({"start": "serve", "address": "http://x", "ready_seconds": 0}, "live.ready_seconds"),
        ({"start": "serve", "address": "http://x", "ready_seconds": "5"}, "live.ready_seconds"),
        ({"start": "serve", "address": "http://x", "ready_seconds": True}, "live.ready_seconds"),
        ({"start": "serve", "address": "http://x", "stop": ""}, "live.stop"),
        ({"start": "serve", "address": "http://x", "needs": "TOKEN"}, "live.needs"),
        ({"start": "serve", "address": "http://x", "needs": ["TOKEN=secret"]}, "live.needs"),
        ({"start": "serve", "address": "http://x", "proven_head": 3}, "live.proven_head"),
        ({"start": "serve", "address": "http://x", "proven_at": 3}, "live.proven_at"),
        ({"start": "serve", "address": "http://x", "stop": 5}, "live.stop"),
        ({"start": "serve", "address": "http://[::1"}, "live.address"),
        ({"start": "serve", "address": "http://x", "extra": 1}, "live.extra"),
    ],
)
def test_bad_live_values_are_refused_and_named(tmp_path, block, field):
    answer = afkv2_config.read_config(make_repo(tmp_path, {**FULL, "live": block}))
    assert answer["ok"] is False
    assert answer["error"]["code"] == "bad-value"
    assert field in answer["error"]["reason"]


def link_worktree(git_folder, tree, branch="feat/a", relative=False):
    """A linked worktree as git lays it out: `tree` holds a `.git` file that names its folder inside the shared git folder."""
    own = git_folder / "worktrees" / tree.name
    own.mkdir(parents=True)
    tree.mkdir(parents=True)
    (tree / ".git").write_text(f"gitdir: {Path(os.path.relpath(own, tree) if relative else own).as_posix()}\n", encoding="utf-8")
    (own / "commondir").write_text("../..\n", encoding="utf-8")
    (own / "HEAD").write_text(f"ref: refs/heads/{branch}\n", encoding="utf-8")
    return tree


def keep_live(repo, branch_file, block):
    folder = repo / ".git" / "afkv2" / "live"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{branch_file}.json").write_text(json.dumps(block), encoding="utf-8")
    return folder / f"{branch_file}.json"


@pytest.mark.parametrize("relative", [False, True])
def test_a_linked_worktree_reads_the_file_of_the_main_checkout_and_keeps_its_own_paths(tmp_path, relative):
    repo = make_repo(tmp_path, FULL)
    tree = link_worktree(repo / ".git", tmp_path / "trees" / "a", relative=relative)
    (tree / "src").mkdir()
    answer = afkv2_config.read_config(tree / "src")
    assert answer["config_file"] == str(repo / ".afkv2" / "config.json")
    assert (answer["repo_root"], answer["spec_folder"]) == (str(tree), str(tree / "docs" / "specs"))


def test_a_linked_worktree_with_its_own_file_reads_that_file(tmp_path):
    repo = make_repo(tmp_path, FULL)
    tree = link_worktree(repo / ".git", tmp_path / "trees" / "a")
    (tree / ".afkv2").mkdir()
    (tree / ".afkv2" / "config.json").write_text(json.dumps({"spec_folder": "own"}), encoding="utf-8")
    answer = afkv2_config.read_config(tree)
    assert (answer["config_file"], answer["spec_folder"]) == (str(tree / ".afkv2" / "config.json"), str(tree / "own"))


def test_with_no_config_the_refusal_names_the_worktree_the_main_checkout_and_setup(tmp_path):
    repo = make_repo(tmp_path, None)
    error = afkv2_config.read_config(link_worktree(repo / ".git", tmp_path / "trees" / "a"))["error"]
    assert error["code"] == "no-config"
    assert all(word in error["reason"] for word in (str(tmp_path / "trees" / "a"), str(repo), "/afkv2:setup"))


def test_a_submodule_and_a_worktree_of_a_bare_repository_have_no_main_checkout(tmp_path):
    outer = make_repo(tmp_path, FULL)
    (outer / ".git" / "modules" / "sub").mkdir(parents=True)
    (outer / "sub").mkdir()
    (outer / "sub" / ".git").write_text("gitdir: ../.git/modules/sub\n", encoding="utf-8")
    tree = link_worktree(tmp_path / "bare.git", tmp_path / "trees" / "a")
    for folder in (outer / "sub", tree):
        assert afkv2_config.main_checkout(folder) is None
        assert afkv2_config.read_config(folder)["error"]["code"] == "no-config"


def test_the_block_proven_on_this_branch_comes_before_the_one_in_the_config(tmp_path):
    old = {**LIVE, "address": "http://127.0.0.1:1"}
    repo = make_repo(tmp_path, {**FULL, "live": old})
    a = link_worktree(repo / ".git", tmp_path / "trees" / "a", "feat/a")
    b = link_worktree(repo / ".git", tmp_path / "trees" / "b", "feat/b")
    assert afkv2_config.read_config(repo)["live"] == old
    kept = keep_live(repo, "feat%2Fa", LIVE)
    assert afkv2_config.live_record(a) == kept
    assert afkv2_config.read_config(a)["live"] == LIVE
    (b / ".afkv2").mkdir()
    (b / ".afkv2" / "config.json").write_text(json.dumps({**FULL, "live": old}), encoding="utf-8")
    assert afkv2_config.read_config(b)["live"] == old
    assert not {"live", "live_draft"} & set(afkv2_config.read_config(a, with_live=False))


NO_PROOF = {name: LIVE[name] for name in ("start", "address", "ready_seconds", "stop", "needs")}


@pytest.mark.parametrize("old, draft", [(LIVE, NO_PROOF), ({"start": ""}, None)])
def test_a_block_in_the_config_of_the_main_checkout_is_only_a_draft_for_a_linked_worktree(tmp_path, old, draft):
    """The block came with no branch of the worktree, and a bad one cannot stop the worktree."""
    repo = make_repo(tmp_path, {**FULL, "live": old})
    tree = link_worktree(repo / ".git", tmp_path / "trees" / "a", "feat/a")
    answer = afkv2_config.read_config(tree)
    assert answer["ok"] and "live" not in answer
    assert answer.get("live_draft") == draft
    keep_live(repo, "feat%2Fnew", {**LIVE, "start": "newer"})
    assert afkv2_config.read_config(tree)["live_draft"]["start"] == "newer"


def test_a_block_proven_on_another_branch_is_a_draft_and_never_the_live_block(tmp_path):
    repo = make_repo(tmp_path, FULL)
    tree = link_worktree(repo / ".git", tmp_path / "trees" / "a", "feat/a")
    assert "live_draft" not in afkv2_config.read_config(tree)
    times = {"feat%2Fold": 1_000, "feat%2Fnew": 3_000, "feat%2Fbroken": 4_000}
    for name, when in times.items():
        os.utime(keep_live(repo, name, {**LIVE, "start": name}), (when, when))
    (repo / ".git" / "afkv2" / "live" / "feat%2Fbroken.json").write_text("{not json", encoding="utf-8")
    answer = afkv2_config.read_config(tree)
    assert "live" not in answer and answer["live_draft"] == {**NO_PROOF, "start": "feat%2Fnew"}
    keep_live(repo, "feat%2Fa", LIVE)
    assert "live_draft" not in afkv2_config.read_config(tree)


def test_a_checkout_on_no_branch_has_no_record(tmp_path):
    repo = make_repo(tmp_path, {**FULL, "live": LIVE})
    (repo / ".git" / "HEAD").write_text("a" * 40 + "\n", encoding="utf-8")
    assert afkv2_config.live_record(repo) is None
    assert afkv2_config.read_config(repo)["live"] == LIVE


def test_a_broken_record_is_unreadable_and_named(tmp_path):
    repo = make_repo(tmp_path, FULL)
    (repo / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    record = keep_live(repo, "main", LIVE)
    record.write_text("{not json", encoding="utf-8")
    error = afkv2_config.read_config(repo)["error"]
    assert error["code"] == "unreadable" and str(record) in error["reason"]


def test_a_read_in_a_worktree_starts_no_process(tmp_path, monkeypatch):
    repo = make_repo(tmp_path, FULL)
    tree = link_worktree(repo / ".git", tmp_path / "trees" / "a")
    keep_live(repo, "feat%2Fa", LIVE)

    def refuse(*args, **kwargs):
        raise AssertionError(f"started {args}")

    monkeypatch.setattr(subprocess, "Popen", refuse)
    assert afkv2_config.read_config(tree)["live"] == LIVE


def test_a_repository_in_the_reftable_format_keeps_1_record_per_branch(tmp_path):
    """There the HEAD file of every checkout names the same placeholder branch."""
    repo = tmp_path / "repo"
    made = subprocess.run(["git", "init", "-q", "--ref-format=reftable", "-b", "feat/a", str(repo)], capture_output=True, stdin=subprocess.DEVNULL)
    if made.returncode:
        pytest.skip("this git has no reftable format")
    assert afkv2_config.live_record(repo).name == "feat%2Fa.json"
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "one"], cwd=repo, check=True)
    subprocess.run(["git", "checkout", "-q", "--detach"], cwd=repo, check=True)
    assert afkv2_config.live_record(repo) is None


WEB = {"name": "web", "source": "frontend/src", "catalog": "docs/catalog/web"}
ADMIN = {"name": "admin-2", "source": "admin", "catalog": "docs/catalog/admin"}


@pytest.mark.parametrize("config", [FULL, {**FULL, "frontends": None}])
def test_frontends_answer_an_empty_list_when_absent(tmp_path, config):
    answer = afkv2_config.read_config(make_repo(tmp_path, config))
    assert answer["ok"] is True
    assert answer["frontends"] == []


def test_frontends_answer_each_entry_as_written(tmp_path):
    answer = afkv2_config.read_config(make_repo(tmp_path, {**FULL, "frontends": [WEB, ADMIN]}))
    assert answer["ok"] is True
    assert answer["frontends"] == [WEB, ADMIN]


@pytest.mark.parametrize(
    "frontends, field",
    [
        ([WEB, {**ADMIN, "name": "web"}], "frontends[1].name"),
        ([WEB, {**ADMIN, "catalog": "docs/catalog/web"}], "frontends[1].catalog"),
        ([WEB, {**ADMIN, "catalog": "docs/catalog/web/"}], "frontends[1].catalog"),
        ([WEB, {**ADMIN, "catalog": "Docs/Catalog/WEB"}], "frontends[1].catalog"),
        ([{**WEB, "source": "/abs/src"}], "frontends[0].source"),
        ([{**WEB, "catalog": "/abs/catalog"}], "frontends[0].catalog"),
        ([{**WEB, "source": "../outside"}], "frontends[0].source"),
        ([{**WEB, "catalog": "docs/../../x"}], "frontends[0].catalog"),
        ([{**WEB, "name": "Web"}], "frontends[0].name"),
        ([{**WEB, "name": "web_app"}], "frontends[0].name"),
        ([{**WEB, "name": ""}], "frontends[0].name"),
        ([{**WEB, "name": 3}], "frontends[0].name"),
        ([{**WEB, "source": ""}], "frontends[0].source"),
        ([{k: v for k, v in WEB.items() if k != "catalog"}], "frontends[0].catalog"),
        ([{**WEB, "extra": 1}], "frontends[0].extra"),
        (["web"], "frontends[0]"),
        ({"web": WEB}, "frontends"),
        pytest.param(
            [{**WEB, "source": "C:/abs"}],
            "frontends[0].source",
            marks=pytest.mark.skipif(sys.platform != "win32", reason="a drive letter is absolute only on Windows"),
        ),
    ],
)
def test_bad_frontends_are_refused_and_named(tmp_path, frontends, field):
    answer = afkv2_config.read_config(make_repo(tmp_path, {**FULL, "frontends": frontends}))
    assert answer["ok"] is False
    assert answer["error"]["code"] == "bad-value"
    assert field in answer["error"]["reason"]


def test_without_frontends_a_bad_list_is_no_refusal_and_no_key(tmp_path):
    answer = afkv2_config.read_config(make_repo(tmp_path, {**FULL, "frontends": [WEB, WEB]}), with_frontends=False)
    assert answer["ok"] is True, f"input: frontends [WEB, WEB], with_frontends=False\nexpected: ok\nactual: {answer}"
    assert "frontends" not in answer, f"input: with_frontends=False\nexpected: no frontends key\nactual: {answer}"


def test_check_frontends_answers_an_empty_list_for_none():
    assert afkv2_config._check_frontends(None) == []


def test_read_command_answers_frontends_and_exits_1_on_a_bad_list(tmp_path):
    code, answer = run_reader("read", cwd=make_repo(tmp_path, {**FULL, "frontends": [WEB]}))
    assert code == 0
    assert answer["frontends"] == [WEB]
    bad = make_repo(tmp_path / "bad", {**FULL, "frontends": [WEB, WEB]})
    code, answer = run_reader("read", cwd=bad)
    assert code == 1
    assert answer["error"]["code"] == "bad-value"


PLUGIN = SCRIPTS.parent
# Each probe runs in a child process in the repository, so its sys.path changes stay out of this test process.
OPT_OUT_PROBES = {
    "page_home._spec_pages (direct caller)": (
        [PLUGIN / "skills" / "use-lavish" / "scripts"],
        "import page_home; print(json.dumps({'ok': True, 'pages': str(page_home._spec_pages('PROJ-7'))}))"),
    "tracker settings.read_config (runs `read --no-frontends`)": (
        [PLUGIN / "ports"],
        "from tracker import settings; print(json.dumps(settings.read_config() or {'ok': False}))"),
}


def run_probe(paths, code, cwd):
    script = f"import json, sys; sys.path[:0] = {[str(p) for p in paths]!r}\n{code}"
    done = subprocess.run([sys.executable, "-c", script], cwd=cwd, capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, timeout=60)
    return done.returncode, done.stdout, done.stderr


@pytest.mark.parametrize("caller", sorted(OPT_OUT_PROBES))
def test_a_caller_that_never_reads_frontends_reads_a_config_with_a_bad_list(tmp_path, caller):
    repo = make_repo(tmp_path, {**FULL, "frontends": [WEB, WEB]})
    code, out, err = run_probe(*OPT_OUT_PROBES[caller], cwd=repo)
    given = f"input: {caller}, config frontends [web, web]"
    assert code == 0, f"{given}\nexpected: exit 0\nactual: exit {code}, stdout {out!r}, stderr {err!r}"
    answer = json.loads(out)
    assert answer.get("ok") is True, f"{given}\nexpected: an ok answer\nactual: {answer}"


def test_read_command_with_no_frontends_skips_a_bad_list(tmp_path):
    code, answer = run_reader("read", "--no-frontends", cwd=make_repo(tmp_path, {**FULL, "frontends": [WEB, WEB]}))
    assert (code, answer.get("ok"), "frontends" in answer) == (0, True, False), \
        f"input: read --no-frontends, frontends [web, web]\nexpected: exit 0, ok, no frontends key\nactual: exit {code}, {answer}"


def test_prototype_files_still_refuses_a_bad_frontends_list(tmp_path):
    repo = make_repo(tmp_path, {**FULL, "frontends": [WEB, WEB]})
    code, out, err = run_probe(
        [PLUGIN / "skills" / "prototype" / "scripts"],
        "import prototype_files\ntry:\n    prototype_files._config()\n    print(json.dumps({'code': None}))\n"
        "except prototype_files.Refusal as r:\n    print(json.dumps({'code': r.code}))", cwd=repo)
    actual = json.loads(out)["code"] if code == 0 else f"exit {code}, stderr {err!r}"
    assert actual == "bad-value", f"input: prototype_files._config, frontends [web, web]\nexpected: bad-value\nactual: {actual}"
