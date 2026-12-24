import json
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


# A repository can ignore `.afkv2/` in git: the worktree of a run branch then reads the file of its feature worktree.


def git(cwd, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t.test", "-c", "commit.gpgsign=false", *args],
                   cwd=cwd, check=True, capture_output=True, timeout=60)


@pytest.fixture
def ignoring(tmp_path):
    """(the main checkout, the worktree of feat/x with a config that git ignores, the worktree of feat/x-run)."""
    main, feature, run = tmp_path / "main", tmp_path / "feature", tmp_path / "run"
    main.mkdir()
    git(main, "init", "-q", "-b", "main")
    (main / ".gitignore").write_text("/.afkv2/\n", "utf-8")
    git(main, "add", ".gitignore")
    git(main, "commit", "-qm", "base")
    git(main, "worktree", "add", "-q", "-b", "feat/x", str(feature))
    git(main, "worktree", "add", "-q", "-b", "feat/x-run", str(run))
    write_config(feature, {**FULL, "live": LIVE})
    return main, feature, run


def write_config(folder, config):
    (folder / ".afkv2").mkdir(exist_ok=True)
    (folder / ".afkv2" / "config.json").write_text(json.dumps(config), "utf-8")


def test_a_run_worktree_reads_the_config_of_the_feature_worktree_and_keeps_its_own_root(ignoring):
    _, feature, run = ignoring
    (run / "deep").mkdir()
    answer = afkv2_config.read_config(run / "deep")
    assert answer["ok"], answer
    assert Path(answer["config_file"]) == feature / ".afkv2" / "config.json"
    assert answer["repo_root"] == str(run) and answer["spec_folder"] == str(run / "docs" / "specs")
    assert answer["live"]["proven_head"] == LIVE["proven_head"]


def test_a_run_worktree_with_a_config_of_its_own_reads_that_one(ignoring):
    _, _, run = ignoring
    write_config(run, {**FULL, "forge": "gitlab"})
    answer = afkv2_config.read_config(run)
    assert answer["forge"] == "gitlab" and "live" not in answer


def test_a_worktree_of_no_run_branch_borrows_no_config(ignoring, tmp_path):
    main, _, _ = ignoring
    other = tmp_path / "other"
    git(main, "worktree", "add", "-q", "-b", "feat/y", str(other))
    assert afkv2_config.read_config(other)["error"]["code"] == "no-config"


def test_a_run_worktree_whose_feature_worktree_holds_no_config_refuses(ignoring):
    _, feature, run = ignoring
    (feature / ".afkv2" / "config.json").unlink()
    assert afkv2_config.read_config(run)["error"]["code"] == "no-config"
